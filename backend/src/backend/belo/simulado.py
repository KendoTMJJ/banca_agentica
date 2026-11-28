"""Simulador de Belo: saldos en un JSON, idempotencia por clave como un proveedor real.

Cada escritura guarda ``clave → (huella, resultado)``: la misma clave con los mismos datos
devuelve el mismo resultado sin volver a mover dinero; con otros datos, ``clave_reutilizada``.
Un error de negocio (saldo insuficiente, parámetro inválido) no queda guardado: no movió nada.

Convención de cuentas (igual que ``core.modelos.cuenta_operativa``): ``cuenta_<moneda>``;
el ahorro en USDC vive en ``rendimiento_usdc``. Sin lógica de negocio: eso es del núcleo.
"""

import hashlib
import json
import threading
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path

from backend.belo.cliente import ErrorBeloNoDisponible
from backend.belo.cotizaciones import fuente_cotizaciones

SEMILLA = Path(__file__).with_name("datos_semilla.json")
ESTADO = Path(__file__).resolve().parents[3] / "datos" / "belo_estado.json"  # backend/datos/
DOS_DECIMALES = Decimal("0.01")
CUENTA_RENDIMIENTO = "rendimiento_usdc"
FALLAS = (None, "caida_antes", "timeout_despues")


def _monto_valido(monto) -> Decimal | None:
    """Como un proveedor real: positivo, finito y con máximo 2 decimales. None si no cumple.

    Es una segunda barrera: el núcleo ya valida, pero el simulador no debe aceptar un
    monto negativo (invertiría la transferencia) ni redondear en silencio.
    """
    try:
        valor = Decimal(str(monto))
        if not valor.is_finite() or valor <= 0 or valor != valor.quantize(DOS_DECIMALES):
            return None
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    return valor.quantize(DOS_DECIMALES)  # "100" y "100.00" deben dar la misma huella


def _cuenta(moneda: str) -> str | None:
    """cuenta_<moneda>; USDC no tiene cuenta operativa (vive en rendimiento_usdc)."""
    return None if str(moneda).upper() == "USDC" else f"cuenta_{str(moneda).lower()}"


def _error(codigo: str) -> dict:
    return {"ok": False, "error": codigo}


class ClienteBeloSimulado:
    def __init__(self):
        self._candado = threading.Lock()
        self._estado = json.loads(
            (ESTADO if ESTADO.exists() else SEMILLA).read_text("utf-8")
        )
        self._estado.setdefault("ejecuciones", {})   # clave_idempotencia -> {huella, resultado}
        self._estado.setdefault("pagos", [])
        self._falla: str | None = None               # solo en memoria: se usa una vez

    def _guardar(self):
        ESTADO.parent.mkdir(exist_ok=True)
        temporal = ESTADO.with_suffix(".tmp")
        temporal.write_text(json.dumps(self._estado, indent=2), "utf-8")
        temporal.replace(ESTADO)

    # ---------------------------------------------------------------- lecturas

    def obtener_saldos(self):
        with self._candado:
            return [{"cuenta": c, **d} for c, d in self._estado["cuentas"].items()]

    def obtener_cotizacion(self, de, a):
        """Cotización real de la API pública de Belo; si falla, respaldo con fuente="respaldo"."""
        return fuente_cotizaciones.obtener(de, a)

    def consultar_operacion(self, clave):
        """Para la reconciliación: ¿Belo procesó esta clave?"""
        with self._candado:
            previa = self._estado["ejecuciones"].get(clave)
        if previa:
            return {"encontrada": True, "estado": "completada", "resultado": previa["resultado"]}
        return {"encontrada": False}

    # ---------------------------------------------------------------- escrituras

    def _una_vez(self, clave, datos: list, aplicar) -> dict:
        """Ejecuta ``aplicar(cuentas)`` una sola vez por clave. ``aplicar`` no toca nada si falla."""
        if not isinstance(clave, str) or not clave:
            return _error("parametro_invalido")
        huella = hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()
        with self._candado:
            if self._falla == "caida_antes":
                self._falla = None
                raise ErrorBeloNoDisponible("Belo no respondió (falla simulada antes de procesar)")
            previa = self._estado["ejecuciones"].get(clave)
            if previa:
                if previa["huella"] != huella:
                    return _error("clave_reutilizada")
                return previa["resultado"]  # misma operación: no se ejecuta de nuevo
            resultado = aplicar(self._estado["cuentas"])
            if not resultado.get("ok"):
                return resultado
            resultado = {"ok": True, "referencia_externa": f"belo_{clave}", **resultado}
            self._estado["ejecuciones"][clave] = {"huella": huella, "resultado": resultado}
            self._guardar()
            if self._falla == "timeout_despues":
                self._falla = None
                raise ErrorBeloNoDisponible("Belo procesó pero la respuesta no llegó (falla simulada)")
            return resultado

    @staticmethod
    def _transferir(cuentas, origen, destino, valor: Decimal, recibido: Decimal | None = None) -> dict | None:
        """Mueve dinero entre cuentas existentes. Devuelve un error, o None si se movió."""
        if origen not in cuentas or (destino is not None and destino not in cuentas):
            return _error("parametro_invalido")
        saldo = Decimal(cuentas[origen]["disponible"])
        if saldo < valor:
            return _error("saldo_insuficiente")
        cuentas[origen]["disponible"] = str(saldo - valor)
        if destino is not None:
            entra = valor if recibido is None else recibido
            cuentas[destino]["disponible"] = str(Decimal(cuentas[destino]["disponible"]) + entra)
        return None

    def mover_entre_cuentas(self, origen, destino, monto, moneda, clave_idempotencia):
        valor = _monto_valido(monto)
        if valor is None:
            return _error("parametro_invalido")

        def aplicar(cuentas):
            if origen in cuentas and destino in cuentas and not (
                cuentas[origen]["moneda"] == cuentas[destino]["moneda"] == moneda
            ):
                return _error("parametro_invalido")  # entre monedas distintas: convertir_moneda
            return self._transferir(cuentas, origen, destino, valor) or {"ok": True}

        # Huella sin el nombre del método: compatible con lo ya guardado en belo_estado.json.
        return self._una_vez(clave_idempotencia, [origen, destino, str(valor), moneda], aplicar)

    def mover_a_rendimiento(self, monto, moneda, clave_idempotencia):
        """USD → USDC 1:1, de cuenta_usd a rendimiento_usdc."""
        valor = _monto_valido(monto)
        if valor is None or moneda != "USD":
            return _error("parametro_invalido")

        def aplicar(cuentas):
            return self._transferir(cuentas, "cuenta_usd", CUENTA_RENDIMIENTO, valor) or {"ok": True}

        return self._una_vez(clave_idempotencia, ["mover_a_rendimiento", str(valor), moneda], aplicar)

    def convertir_moneda(self, de, a, monto, clave_idempotencia):
        """USD → moneda local, a la cotización vigente (bid). Devuelve tasa, monto_recibido y fuente.

        Crea la cuenta de destino si no existía (p. ej. cuenta_cop tras un cambio de país).
        """
        valor = _monto_valido(monto)
        destino = _cuenta(a)
        if valor is None or de != "USD" or destino is None or a == de:
            return _error("parametro_invalido")
        try:
            cotizacion = fuente_cotizaciones.obtener(de, a)   # fuera del candado: puede ir a la red
            tasa = Decimal(str(cotizacion["tasa"]))
            if not tasa.is_finite() or tasa <= 0:
                return _error("parametro_invalido")
        except (ValueError, KeyError, TypeError, ArithmeticError):
            return _error("parametro_invalido")
        recibido = (valor * tasa).quantize(DOS_DECIMALES, rounding=ROUND_DOWN)  # nunca acredita de más

        def aplicar(cuentas):
            cuentas.setdefault(destino, {"moneda": a, "disponible": "0.00"})
            error = self._transferir(cuentas, "cuenta_usd", destino, valor, recibido)
            if error:
                return error
            return {"ok": True, "tasa": str(tasa), "monto_recibido": str(recibido),
                    "fuente": cotizacion.get("fuente", "respaldo")}

        return self._una_vez(clave_idempotencia, ["convertir_moneda", de, a, str(valor)], aplicar)

    def enviar_pago(self, destino, monto, moneda, concepto, clave_idempotencia):
        """Paga a un comercio desde cuenta_<moneda>. El concepto se guarda como dato, nunca se interpreta."""
        valor = _monto_valido(monto)
        origen = _cuenta(moneda)
        if valor is None or origen is None or not isinstance(destino, str) or not destino.strip():
            return _error("parametro_invalido")

        def aplicar(cuentas):
            error = self._transferir(cuentas, origen, None, valor)
            if error:
                return error
            self._estado["pagos"].append({
                "destino": destino[:100], "monto": str(valor), "moneda": moneda,
                "concepto": str(concepto or "")[:200], "clave": clave_idempotencia,
                "fecha": datetime.now(UTC).isoformat(),
            })
            return {"ok": True}

        return self._una_vez(clave_idempotencia, ["enviar_pago", destino, str(valor), moneda], aplicar)

    def congelar_tarjeta(self, id_tarjeta, motivo, clave_idempotencia):
        """Congela la tarjeta. Si ya estaba congelada, igual responde ok (el estado pedido ya se cumple)."""
        def aplicar(_cuentas):
            tarjetas = self._estado.setdefault("tarjetas", {})   # dentro del candado
            if id_tarjeta not in tarjetas:
                return _error("parametro_invalido")
            ya_estaba = tarjetas[id_tarjeta].get("estado") == "congelada"
            tarjetas[id_tarjeta]["estado"] = "congelada"
            return {"ok": True, "ya_estaba_congelada": ya_estaba}

        # El motivo no entra en la huella: es texto explicativo, no cambia la operación.
        return self._una_vez(clave_idempotencia, ["congelar_tarjeta", id_tarjeta], aplicar)

    # ---------------------------------------------------------------- demo

    def configurar_fallas(self, modo: str | None):
        """La próxima escritura falla: "caida_antes" (no procesa) o "timeout_despues" (procesa y no responde)."""
        if modo not in FALLAS:
            raise ValueError(f"Modo de falla desconocido: {modo}. Opciones: {FALLAS}")
        with self._candado:
            self._falla = modo

    def simular_ingreso(self, cliente, monto, moneda, descripcion=""):
        """Disparador de la demo. Lanza ValueError ante un monto inválido o una moneda no soportada."""
        valor = _monto_valido(monto)
        if valor is None:
            raise ValueError(f"Monto de ingreso inválido: {monto}")
        if moneda != "USD":
            raise ValueError("Por ahora el simulador solo acredita ingresos en USD (cuenta_usd)")
        with self._candado:
            cuenta = self._estado["cuentas"]["cuenta_usd"]
            cuenta["disponible"] = str(Decimal(cuenta["disponible"]) + valor)
            self._guardar()

    def reiniciar_demo(self):
        with self._candado:
            self._estado = json.loads(SEMILLA.read_text("utf-8"))
            self._estado["ejecuciones"] = {}
            self._estado["pagos"] = []
            self._falla = None
            self._guardar()
