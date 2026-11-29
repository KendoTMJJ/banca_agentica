"""Simulador de Belo con la MISMA interfaz y los mismos límites que el MCP real (ver belo/cliente.py).

Sirve para las pruebas automáticas y para desarrollar sin saldo real. Puede lo que puede Belo real
y nada más: no mueve dinero a alcancías, no congela tarjetas y nada se ejecuta sin que la persona
lo apruebe. Lo que en la realidad hace la persona tiene un disparador ``simular_*``:

- ``simular_deposito``: llega dinero a la cuenta (lo detecta POST /ingresos/revisar).
- ``simular_aprobacion``: la persona aprueba o rechaza en la app de Belo.
- ``simular_deposito_en_alcancia``: la persona mueve dinero a una alcancía.

El estado vive en ``backend/datos/belo_estado.json`` (escritura atómica).
"""

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

from backend import config, contexto
from backend.belo.cliente import (
    TIPOS_DE_DESTINO,
    ErrorBeloNoDisponible,
    ErrorBeloRechazo,
    consulta_para_reconciliar,
)
from backend.belo.cotizaciones import fuente_cotizaciones

SEMILLA = Path(__file__).with_name("datos_semilla.json")
ESTADO = config.simulador_ruta_estado()   # SIMULADOR_RUTA_ESTADO en backend/.env
VERSION = 2
DOS_DECIMALES = Decimal("0.01")
SIN_DECIMALES = {"CLP", "COP"}             # en Belo, pesos chilenos y colombianos van sin decimales
MONEDAS_DOLAR = {"USD", "USDC"}
FALLAS = (None, "caida_antes", "timeout_despues")


def _monto_valido(monto) -> Decimal | None:
    """Como un proveedor real: positivo, finito y con máximo 2 decimales. None si no cumple."""
    try:
        valor = Decimal(str(monto))
        if not valor.is_finite() or valor <= 0 or valor != valor.quantize(DOS_DECIMALES):
            return None
    except (InvalidOperation, ValueError, ArithmeticError):
        return None
    return valor.quantize(DOS_DECIMALES)


def _redondear(valor: Decimal, moneda: str) -> Decimal:
    """Hacia abajo (nunca acredita de más), con los decimales de la moneda en Belo."""
    return valor.quantize(Decimal(1) if moneda in SIN_DECIMALES else DOS_DECIMALES, rounding=ROUND_DOWN)


class ClienteBeloSimulado:
    def __init__(self, reloj: Callable[[], datetime] | None = None):
        self._candado = threading.Lock()
        self._reloj = reloj or (lambda: datetime.now(UTC))
        self._falla: str | None = None
        # Con usuario, el estado vive en su carpeta (cada persona tiene su propio simulador). Sin
        # usuario, ESTADO (las pruebas la reemplazan con monkeypatch).
        self._ruta_propia = config.simulador_ruta_estado() if contexto.usuario() else None
        self._estado = self._cargar()

    # ---------------------------------------------------------------- estado

    @property
    def _ruta(self) -> Path:
        return self._ruta_propia or ESTADO

    def _cargar(self) -> dict:
        if self._ruta.exists():
            estado = json.loads(self._ruta.read_text("utf-8"))
            if estado.get("version") == VERSION:
                return estado
        return json.loads(SEMILLA.read_text("utf-8"))      # estado de una versión vieja: se descarta

    def _guardar(self) -> None:
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = self._ruta.with_suffix(".tmp")
        temporal.write_text(json.dumps(self._estado, indent=2), "utf-8")
        temporal.replace(self._ruta)

    def _ahora(self) -> datetime:
        return self._reloj()

    def _cuenta(self, moneda: str) -> Decimal:
        if moneda not in self._estado["cuentas"]:
            raise ErrorBeloRechazo("parametro_invalido")
        return Decimal(self._estado["cuentas"][moneda])

    def _mover(self, moneda: str, cambio: Decimal) -> None:
        self._estado["cuentas"][moneda] = str(self._cuenta(moneda) + cambio)

    def _transaccion(self, id_transaccion: str) -> dict:
        tx = self._estado["transacciones"].get(id_transaccion)
        if tx is None:
            raise ErrorBeloRechazo("no_encontrada")
        return tx

    def _vigente(self, tx: dict) -> dict:
        """Vence lo que esperaba la aprobación y liquida lo aprobado (Belo liquida en segundo plano)."""
        ahora = self._ahora()
        if tx["estado"] == "esperando_aprobacion" and ahora > datetime.fromisoformat(tx["vence_aprobacion"]):
            tx.update(estado="fallida", aprobacion="vencida")
        elif tx["estado"] == "procesando":
            tx["estado"] = "completada"
        return tx

    @staticmethod
    def _publica(tx: dict) -> dict:
        return dict(tx)

    def _fallar_antes(self) -> None:
        if self._falla == "caida_antes":
            self._falla = None
            raise ErrorBeloNoDisponible("Belo no respondió (falla simulada antes de procesar)")

    def _fallar_despues(self) -> None:
        if self._falla == "timeout_despues":
            self._falla = None
            raise ErrorBeloNoDisponible("Belo procesó pero la respuesta no llegó (falla simulada)")

    # ---------------------------------------------------------------- lecturas

    def obtener_saldos(self) -> list[dict]:
        with self._candado:
            return [{"cuenta": f"cuenta_{m.lower()}", "moneda": m, "disponible": v}
                    for m, v in self._estado["cuentas"].items()]

    def obtener_rendimientos(self) -> dict[str, str]:
        return dict(self._estado.get("rendimientos", {}))

    def obtener_cotizacion(self, de, a):
        """Cotización real de la API pública de Belo; si falla, respaldo con fuente="respaldo"."""
        return fuente_cotizaciones.obtener(de, a)

    def obtener_alcancias(self, moneda: str | None = None) -> list[dict]:
        with self._candado:
            return [{"id": id_, **datos} for id_, datos in self._estado["alcancias"].items()
                    if moneda is None or datos["moneda"] == moneda]

    def obtener_movimientos(self, desde: str | None = None, tipo: str | None = None, limite: int = 50) -> list[dict]:
        """Como Belo: solo lo confirmado (una cotización nunca confirmada no aparece), más nuevo primero."""
        limite = max(1, min(limite, 100))
        with self._candado:
            movimientos = [self._publica(self._vigente(tx)) for tx in self._estado["transacciones"].values()
                           if tx["estado"] != "cotizada"]
        if desde:
            movimientos = [m for m in movimientos if m["fecha"] >= datetime.fromisoformat(desde).astimezone(UTC).isoformat()]
        if tipo:
            movimientos = [m for m in movimientos if m["tipo"] == tipo]
        return sorted(movimientos, key=lambda m: m["fecha"], reverse=True)[:limite]

    def obtener_transaccion(self, id_transaccion: str) -> dict:
        with self._candado:
            tx = self._vigente(self._transaccion(id_transaccion))
            self._guardar()
            return self._publica(tx)

    def consultar_operacion(self, clave: str) -> dict:
        """Para la reconciliación: la clave es el id de la transacción cotizada."""
        try:
            return consulta_para_reconciliar(self.obtener_transaccion(clave))
        except ErrorBeloRechazo:
            return {"encontrada": False}

    # ---------------------------------------------------------------- escrituras en dos pasos

    def _nueva(self, **datos) -> dict:
        ahora = self._ahora()
        tx = {"id": str(uuid4()), "estado": "cotizada", "aprobacion": None, "fecha": ahora.isoformat(),
              "entrante": False, "contraparte": None, "comision": "0.00",
              "vence": (ahora + config.simulador_vigencia_cotizacion()).isoformat(), **datos}
        self._estado["transacciones"][tx["id"]] = tx
        self._guardar()
        return self._publica(tx)

    def cotizar_conversion(self, de: str, a: str, monto: str) -> dict:
        """Dólares (USD o USDC) → moneda local, a la cotización vigente. No mueve nada."""
        valor = _monto_valido(monto)
        if valor is None or de not in MONEDAS_DOLAR or a in MONEDAS_DOLAR:
            raise ErrorBeloRechazo("parametro_invalido")
        try:
            tasa = Decimal(str(fuente_cotizaciones.obtener("USD", a)["tasa"]))   # fuera del candado: red
        except (ValueError, KeyError, TypeError, ArithmeticError) as error:
            raise ErrorBeloRechazo("parametro_invalido") from error
        with self._candado:
            self._fallar_antes()
            self._cuenta(a)
            return self._nueva(tipo="conversion", moneda=de, monto=str(valor), moneda_destino=a,
                               monto_destino=str(_redondear(valor * tasa, a)), precio=str(tasa))

    def cotizar_transferencia(self, destino: str, tipo_destino: str, monto: str, moneda: str) -> dict:
        """A un alias, CBU, CVU, belotag o mail. No mueve nada."""
        valor = _monto_valido(monto)
        if (valor is None or tipo_destino not in TIPOS_DE_DESTINO or not isinstance(destino, str)
                or not destino.strip() or len(destino) > 100):
            raise ErrorBeloRechazo("parametro_invalido")
        with self._candado:
            self._fallar_antes()
            self._cuenta(moneda)
            return self._nueva(tipo="transferencia", moneda=moneda, monto=str(valor),
                               destino=destino.strip(), tipo_destino=tipo_destino)

    def confirmar_operacion(self, id_transaccion: str, tipo: str) -> dict:
        """Belo le pide a la persona que la apruebe. Idempotente: confirmar dos veces no duplica."""
        with self._candado:
            self._fallar_antes()
            tx = self._transaccion(id_transaccion)
            if tx["tipo"] != tipo:
                raise ErrorBeloRechazo("parametro_invalido")
            if tx["estado"] != "cotizada":
                return self._publica(self._vigente(tx))
            ahora = self._ahora()
            if ahora > datetime.fromisoformat(tx["vence"]):
                raise ErrorBeloRechazo("cotizacion_vencida")
            tx.update(estado="esperando_aprobacion", aprobacion="esperando",
                      vence_aprobacion=(ahora + config.simulador_vigencia_aprobacion()).isoformat(),
                      link=f"{config.simulador_url_aprobacion()}/{tx['id']}")
            self._guardar()
            self._fallar_despues()
            return self._publica(tx)

    # ---------------------------------------------------------------- lo que hace la persona (demo)

    def simular_aprobacion(self, id_transaccion: str, aprobar: bool = True) -> dict:
        """La persona aprueba o rechaza en la app de Belo. Aprobada sin saldo: fallida, sin mover nada."""
        with self._candado:
            tx = self._vigente(self._transaccion(id_transaccion))
            if tx["estado"] != "esperando_aprobacion":
                raise ValueError(f"La transacción está en '{tx['estado']}': no espera aprobación")
            if not aprobar:
                tx.update(estado="fallida", aprobacion="rechazada")
            else:
                monto = Decimal(tx["monto"])
                if self._cuenta(tx["moneda"]) < monto:
                    tx.update(estado="fallida", aprobacion="aprobada", motivo="saldo_insuficiente")
                else:
                    self._mover(tx["moneda"], -monto)
                    if tx["tipo"] == "conversion":
                        self._mover(tx["moneda_destino"], Decimal(tx["monto_destino"]))
                    tx.update(estado="procesando", aprobacion="aprobada")   # se liquida en la próxima lectura
            self._guardar()
            return self._publica(tx)

    def simular_deposito(self, monto: str, moneda: str = "USD", de: str = "Estudio Norte") -> str:
        """Llega dinero a la cuenta. Devuelve el id de la transacción (como el ledger de Belo)."""
        valor = _monto_valido(monto)
        if valor is None:
            raise ValueError(f"Monto de depósito inválido: {monto}")
        with self._candado:
            if moneda not in self._estado["cuentas"]:
                raise ValueError(f"Moneda no soportada: {moneda}")
            self._mover(moneda, valor)
            tx = {"id": str(uuid4()), "tipo": "deposito", "estado": "completada", "aprobacion": None,
                  "fecha": self._ahora().isoformat(), "moneda": moneda, "monto": str(valor),
                  "entrante": True, "contraparte": str(de)[:100]}
            self._estado["transacciones"][tx["id"]] = tx
            self._guardar()
            return tx["id"]

    def simular_deposito_en_alcancia(self, alcancia_id: str, monto: str) -> dict:
        """La persona mueve dinero de su saldo a una alcancía (el MCP no puede hacerlo)."""
        valor = _monto_valido(monto)
        with self._candado:
            alcancia = self._estado["alcancias"].get(str(alcancia_id))
            if alcancia is None or valor is None:
                raise ValueError("Alcancía o monto inválido")
            if self._cuenta(alcancia["moneda"]) < valor:
                raise ValueError("Saldo insuficiente para mover a la alcancía")
            self._mover(alcancia["moneda"], -valor)
            alcancia["saldo"] = str(Decimal(alcancia["saldo"]) + valor)
            self._guardar()
            return {"id": str(alcancia_id), **alcancia}

    def configurar_fallas(self, modo: str | None) -> None:
        """La próxima cotización o confirmación falla: "caida_antes" o "timeout_despues"."""
        if modo not in FALLAS:
            raise ValueError(f"Modo de falla desconocido: {modo}. Opciones: {FALLAS}")
        with self._candado:
            self._falla = modo

    def reiniciar_demo(self) -> None:
        with self._candado:
            self._estado = json.loads(SEMILLA.read_text("utf-8"))
            self._falla = None
            self._guardar()

