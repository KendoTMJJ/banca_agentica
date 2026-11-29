"""Operaciones: listar, ver, y las decisiones de la persona (aprobar / rechazar)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.agentes.facturas import PREFIJO_HILO, continuar_pago
from backend.api.dependencias import (
    BeloDep,
    Flujo,
    FlujoDep,
    es_flujo_no_encontrado,
    log,
)
from backend.belo import obtener_belo
from backend.core.bitacora import registrar_evento
from backend.core.decision import aprobar_operacion, rechazar_operacion
from backend.core.modelos import EstadoOperacion, Operacion, TransicionInvalida
from backend.core.operaciones import listar_operaciones, obtener_operacion
from backend.core.reconciliacion import reconciliar

router = APIRouter(prefix="/operaciones", tags=["operaciones"])


class DecisionPersona(BaseModel):
    aprobado_por: str = Field(default="persona", min_length=1, max_length=50)
    comentario: str | None = Field(default=None, max_length=300)


@router.get("", response_model=list[Operacion])
def listar(estado: EstadoOperacion | None = None, limite: Annotated[int, Query(ge=1, le=500)] = 100):
    """Más reciente primero."""
    return listar_operaciones(estado=estado, limite=limite)


@router.get("/{op_id}", response_model=Operacion)
def ver(op_id: str):
    return obtener_operacion(op_id)


def _seguir(flujo: Flujo, operacion: Operacion) -> None:
    """Un pago de factura no tiene grafo: se ejecuta directo si quedó aprobado. El resto, el grafo."""
    if operacion.thread_id.startswith(PREFIJO_HILO):
        continuar_pago(obtener_operacion(operacion.id), obtener_belo())
    else:
        flujo.reanudar(operacion.thread_id)


def _reanudar(flujo: Flujo, operacion: Operacion) -> None:
    """La decisión ya quedó guardada; si el grafo falla al reanudar, se registra y no se pierde nada."""
    try:
        _seguir(flujo, operacion)
    except Exception as error:  # noqa: BLE001 - la decisión de la persona ya está guardada
        log.exception("No se pudo reanudar el flujo %s", operacion.thread_id)
        registrar_evento(operacion.id, "error", f"No se pudo reanudar el flujo tras la decisión: {type(error).__name__}")


@router.post("/{op_id}/aprobar", response_model=Operacion)
def aprobar(op_id: str, flujo: FlujoDep, cuerpo: DecisionPersona | None = None):
    """La persona aprueba. 409 si ya fue decidida o si causaría un pago duplicado."""
    cuerpo = cuerpo or DecisionPersona()
    operacion = aprobar_operacion(op_id, aprobado_por=cuerpo.aprobado_por, comentario=cuerpo.comentario)
    _reanudar(flujo, operacion)
    return obtener_operacion(op_id)


@router.post("/{op_id}/rechazar", response_model=Operacion)
def rechazar(op_id: str, flujo: FlujoDep, cuerpo: DecisionPersona | None = None):
    """La persona rechaza. 409 si ya fue decidida."""
    cuerpo = cuerpo or DecisionPersona()
    operacion = rechazar_operacion(op_id, aprobado_por=cuerpo.aprobado_por, comentario=cuerpo.comentario)
    _reanudar(flujo, operacion)
    return obtener_operacion(op_id)


@router.post("/{op_id}/reanudar", response_model=Operacion)
def reanudar(op_id: str, flujo: FlujoDep):
    """Retoma el flujo de la operación: tras una decisión cuya reanudación falló, cuando Belo vuelve
    después de estar caído (la operación quedó en 'propuesta'), o cuando ya se puede ejecutar algo
    que estaba aprobado.

    Seguro de repetir: el motor decide una vez y ejecutar_operacion llama a Belo una sola vez.
    """
    operacion = obtener_operacion(op_id)
    reanudables = (EstadoOperacion.PROPUESTA, EstadoOperacion.APROBADA, EstadoOperacion.RECHAZADA)
    if operacion.estado not in reanudables:
        raise TransicionInvalida(f"La operación {op_id} está en '{operacion.estado.value}': no hay nada que reanudar")
    try:
        _seguir(flujo, operacion)
    except Exception as error:
        if es_flujo_no_encontrado(error):
            raise HTTPException(status_code=404, detail=f"No existe el flujo {operacion.thread_id}") from error
        log.exception("No se pudo reanudar el flujo %s", operacion.thread_id)
        raise HTTPException(status_code=502, detail="El flujo de agentes no pudo reanudarse; revisa la bitácora") from error
    return obtener_operacion(op_id)


@router.post("/{op_id}/reconciliar", response_model=Operacion)
def reconciliar_operacion(op_id: str, belo: BeloDep, flujo: FlujoDep):
    """Resuelve una operación 'desconocida' preguntándole a Belo. No reintenta nunca.

    Si queda resuelta (ejecutada o fallida), reanuda el flujo para que el explicador la cuente.
    """
    obtener_operacion(op_id)  # 404 si no existe
    if not hasattr(belo, "consultar_operacion"):
        raise HTTPException(status_code=501, detail="El cliente de Belo todavía no permite consultar operaciones")
    operacion = reconciliar(op_id, belo)
    if operacion.estado != EstadoOperacion.DESCONOCIDA:
        _reanudar(flujo, operacion)
    return obtener_operacion(op_id)
