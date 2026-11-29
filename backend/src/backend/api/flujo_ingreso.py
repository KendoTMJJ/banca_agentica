"""Arranque del flujo de agentes para un ingreso ya registrado (lo usan la demo y la detección de depósitos)."""

from pydantic import BaseModel

from backend.api.dependencias import Flujo, log
from backend.core.bitacora import registrar_evento
from backend.core.modelos import Ingreso


class RespuestaIngreso(BaseModel):
    ingreso_id: str
    thread_id: str | None     # None si el flujo falló: el ingreso ya quedó registrado y se reintenta con /procesar
    flujo_provisional: bool   # True mientras el grafo de agentes no esté conectado
    aviso: str | None = None


def thread_id_de_ingreso(ingreso_id: str) -> str:
    """El flujo de un cobro siempre es ``ingreso_<id>`` (lo arma el grafo igual)."""
    return f"ingreso_{ingreso_id}"


def iniciar_flujo_de_ingreso(flujo: Flujo, ingreso: Ingreso) -> RespuestaIngreso:
    """El dinero ya entró: si el flujo falla, se registra y se responde igual, para que nadie
    reintente la acreditación (eso sí duplicaría el ingreso)."""
    evento = {
        "tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente,
        "monto": str(ingreso.monto), "moneda": ingreso.moneda.value, "descripcion": ingreso.descripcion,
    }
    provisional = getattr(flujo, "provisional", False)
    try:
        thread_id = flujo.iniciar(evento)
    except Exception as error:  # noqa: BLE001 - el ingreso ya está registrado; el flujo se reintenta aparte
        log.exception("No se pudo iniciar el flujo del ingreso %s", ingreso.id)
        registrar_evento(ingreso.id, "error", f"No se pudo iniciar el flujo del ingreso: {type(error).__name__}")
        return RespuestaIngreso(ingreso_id=ingreso.id, thread_id=None, flujo_provisional=provisional,
                                aviso=f"El ingreso quedó registrado, pero el flujo falló. "
                                      f"Reintenta con POST /demo/ingreso/{ingreso.id}/procesar")
    return RespuestaIngreso(ingreso_id=ingreso.id, thread_id=thread_id, flujo_provisional=provisional)
