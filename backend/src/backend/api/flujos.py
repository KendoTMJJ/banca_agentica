"""Estado de un flujo de agentes: si terminó, qué está esperando y de quién, y la respuesta de
la persona a la propuesta de reparto del sobrante (POST /flujos/{thread_id}/reparto).

El thread_id de un ingreso es ``ingreso_<ingreso_id>`` (lo devuelve POST /demo/ingreso).
"""

from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from backend.api.dependencias import (
    FlujoDep,
    es_flujo_no_encontrado,
    es_sin_propuesta_pendiente,
)
from backend.core.modelos import EstadoOperacion, Operacion, OperacionNoEncontrada
from backend.core.operaciones import obtener_operacion

router = APIRouter(prefix="/flujos", tags=["flujos"])

Espera = Literal["persona", "belo", "reconciliacion"]

# Qué destraba cada estado que todavía no está resuelto.
ESPERA_POR_ESTADO: dict[EstadoOperacion, Espera] = {
    EstadoOperacion.REQUIERE_APROBACION: "persona",       # aprobar o rechazar
    EstadoOperacion.PROPUESTA: "belo",                    # Belo no respondió al decidir: reanudar
    EstadoOperacion.APROBADA: "belo",                     # falta ejecutarla: reanudar
    EstadoOperacion.EJECUTANDO: "belo",
    EstadoOperacion.DESCONOCIDA: "reconciliacion",        # POST /operaciones/{id}/reconciliar
    EstadoOperacion.ESPERANDO_CONFIRMACION: "persona",    # confirmar en la app de Belo (o en el link)
    EstadoOperacion.ESPERANDO_PERSONA: "persona",         # mover el dinero a la alcancía en la app
}


class Pendiente(BaseModel):
    operacion: Operacion
    espera: Espera


class FlujoVista(BaseModel):
    thread_id: str
    terminado: bool
    fase: str | None                 # "ingresos" | "pagos" | "reparto" mientras está en pausa
    esperando: Espera | Literal["reanudar"] | None
    pendientes: list[Pendiente]
    operaciones: list[Operacion]
    plan: dict[str, Any] | None
    reparto: dict[str, Any] | None = None   # propuesta vigente de reparto del sobrante


def _leer(op_id: str) -> Operacion | None:
    try:
        return obtener_operacion(op_id)
    except OperacionNoEncontrada:     # la base se reinició pero el checkpoint quedó
        return None


@router.get("/{thread_id}", response_model=FlujoVista)
def ver_flujo(thread_id: str, flujo: FlujoDep):
    """Estado actual, releído de la base (no el que quedó congelado en la pausa del grafo).

    ``esperando`` resume qué hacer: "persona" (aprobar/rechazar), "belo" (reanudar cuando Belo
    responda o permita la operación), "reconciliacion", "reanudar" (ya no falta nada: retomarlo)
    o None si terminó.
    """
    try:
        crudo = flujo.estado(thread_id)
    except Exception as error:
        if es_flujo_no_encontrado(error):
            raise HTTPException(status_code=404, detail=f"No existe el flujo {thread_id}") from error
        raise
    operaciones = [op for op in map(_leer, crudo.get("ids_operaciones", [])) if op]
    pausa = (crudo.get("esperando") or [{}])[0]
    fase = pausa.get("fase")
    pendientes = []
    for item in pausa.get("pendientes", []):
        op = _leer(item["op_id"])
        if op and op.estado in ESPERA_POR_ESTADO:
            pendientes.append(Pendiente(operacion=op, espera=ESPERA_POR_ESTADO[op.estado]))
    if crudo["terminado"]:
        esperando = None
    elif fase == "reparto":
        esperando = "persona"    # aprobar, ajustar o rechazar la propuesta de reparto
    elif not pendientes:
        esperando = "reanudar"
    else:
        orden = ("persona", "reconciliacion", "belo")   # lo que más urge mostrar primero
        esperando = min((p.espera for p in pendientes), key=orden.index)
    return FlujoVista(thread_id=thread_id, terminado=crudo["terminado"], fase=fase,
                      esperando=esperando, pendientes=pendientes, operaciones=operaciones,
                      plan=crudo.get("plan"), reparto=crudo.get("reparto"))


class RespuestaReparto(BaseModel):
    """Qué hace la persona con la propuesta de reparto.

    - ``aprobar``: se aparta el ahorro propuesto (después, el motor y Belo).
    - ``ajustar``: con ``porcentaje_ahorro`` (del sobrante, 0–100, como texto) o con un ``mensaje``.
    - ``rechazar``: lo que sobró queda en la cuenta.
    """

    accion: Literal["aprobar", "ajustar", "rechazar"]
    porcentaje_ahorro: Decimal | str | None = None
    mensaje: str | None = Field(default=None, max_length=300)


@router.post("/{thread_id}/reparto", response_model=FlujoVista)
def responder_reparto(thread_id: str, respuesta: RespuestaReparto, flujo: FlujoDep):
    """La persona aprueba, ajusta o rechaza la propuesta de reparto. Devuelve el flujo actualizado.

    409 si el flujo no está esperando esa respuesta; 422 si el pedido es inválido.
    """
    try:
        flujo.responder_reparto(thread_id, respuesta.model_dump(mode="json", exclude_none=True))
    except ValidationError as error:
        detalle = "; ".join(e["msg"] for e in error.errors())
        raise HTTPException(status_code=422, detail=detalle) from error
    except Exception as error:
        if es_flujo_no_encontrado(error):
            raise HTTPException(status_code=404, detail=f"No existe el flujo {thread_id}") from error
        if es_sin_propuesta_pendiente(error):
            raise HTTPException(status_code=409, detail="Este flujo no está esperando una respuesta al reparto") from error
        raise
    return ver_flujo(thread_id, flujo)
