import hashlib
import json
import threading
from decimal import Decimal
from pathlib import Path

from backend.belo.cotizaciones import fuente_cotizaciones

SEMILLA = Path(__file__).with_name("datos_semilla.json")
ESTADO = Path(__file__).resolve().parents[3] / "datos" / "belo_estado.json"  # backend/datos/

class ClienteBeloSimulado:
    def __init__(self):
        self._candado = threading.Lock()
        self._estado = json.loads(
            (ESTADO if ESTADO.exists() else SEMILLA).read_text("utf-8")
        )
        # clave_idempotencia -> resultado
        self._estado.setdefault("ejecuciones", {})

    def _guardar(self):
        ESTADO.parent.mkdir(exist_ok=True)
        temporal = ESTADO.with_suffix(".tmp")
        temporal.write_text(json.dumps(self._estado, indent=2), "utf-8")
        temporal.replace(ESTADO)

    def obtener_saldos(self):
        return [{"cuenta": c, **d} for c, d in self._estado["cuentas"].items()]

    def obtener_cotizacion(self, de, a):
        """Cotización real de la API pública de Belo; si falla, respaldo con fuente="respaldo"."""
        return fuente_cotizaciones.obtener(de, a)

    def mover_entre_cuentas(self, origen, destino, monto, moneda, clave_idempotencia):
        monto_normalizado = str(Decimal(monto).quantize(Decimal("0.01")))
        payload = json.dumps(
            [origen, destino, monto_normalizado, moneda], sort_keys=True
        )
        huella = hashlib.sha256(payload.encode()).hexdigest()
        with self._candado:
            previa = self._estado["ejecuciones"].get(clave_idempotencia)
            if previa:
                if previa["huella"] != huella:
                    return {"ok": False, "error": "clave_reutilizada"}
                # misma operación: no ejecuta de nuevo
                return previa["resultado"]

            cuentas = self._estado["cuentas"]
            if origen not in cuentas or destino not in cuentas:
                return {"ok": False, "error": "parametro_invalido"}
            if not (cuentas[origen]["moneda"] == cuentas[destino]["moneda"] == moneda):
                # usar convertir_moneda
                return {"ok": False, "error": "parametro_invalido"}

            saldo = Decimal(cuentas[origen]["disponible"])
            if saldo < Decimal(monto):
                return {"ok": False, "error": "saldo_insuficiente"}

            cuentas[origen]["disponible"] = str(saldo - Decimal(monto))
            cuentas[destino]["disponible"] = str(
                Decimal(cuentas[destino]["disponible"]) + Decimal(monto)
            )
            resultado = {"ok": True, "referencia_externa": f"belo_{clave_idempotencia}"}
            self._estado["ejecuciones"][clave_idempotencia] = {
                "huella": huella,
                "resultado": resultado,
            }
            self._guardar()
            return resultado

    def simular_ingreso(self, cliente, monto, moneda, descripcion=""):
        with self._candado:
            cuenta = self._estado["cuentas"]["cuenta_usd"]
            cuenta["disponible"] = str(Decimal(cuenta["disponible"]) + Decimal(monto))
            self._guardar()

    def reiniciar_demo(self):
        with self._candado:
            self._estado = json.loads(SEMILLA.read_text("utf-8"))
            self._estado["ejecuciones"] = {}
            self._guardar()
