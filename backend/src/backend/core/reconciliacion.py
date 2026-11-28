"""Reconciliación de operaciones 'desconocida' (CONTRATOS §6).

Un timeout no dice si Belo procesó o no. En vez de reintentar a ciegas,
se le pregunta a Belo por la clave de idempotencia y se actúa según la respuesta.

Requiere que el cliente de Belo tenga consultar_operacion(clave_idempotencia).
"""

from backend.belo import ErrorBeloNoDisponible
from backend.core.bitacora import registrar_evento
from backend.core.idempotencia import gestor_idempotencia
from backend.core.maquina_estados import transicionar
from backend.core.modelos import EstadoOperacion, Operacion
from backend.core.operaciones import obtener_operacion


def reconciliar(op_id: str, belo) -> Operacion:
    """Resuelve una operación 'desconocida'. Si Belo no responde, la deja igual."""
    op = obtener_operacion(op_id)
    if op.estado != EstadoOperacion.DESCONOCIDA:
        return op

    try:
        respuesta = belo.consultar_operacion(op.clave_idempotencia)
    except ErrorBeloNoDisponible:
        registrar_evento(op_id, "reconciliacion", "Belo sigue sin responder; se reintentará la consulta")
        return op

    if respuesta.get("encontrada") and respuesta.get("estado") == "completada":
        resultado = respuesta.get("resultado") or {}
        gestor_idempotencia.marcar_completada(
            op.clave_idempotencia, resultado.get("referencia_externa"), resultado
        )
        registrar_evento(op_id, "reconciliacion", "Belo confirma que la operación se procesó una vez")
        return transicionar(op_id, EstadoOperacion.DESCONOCIDA, EstadoOperacion.EJECUTADA, resultado=resultado)

    if not respuesta.get("encontrada"):
        gestor_idempotencia.marcar_fallida(op.clave_idempotencia, "no_procesada_en_belo")
        registrar_evento(op_id, "reconciliacion", "Belo confirma que la operación NO se procesó")
        return transicionar(op_id, EstadoOperacion.DESCONOCIDA, EstadoOperacion.FALLIDA)

    registrar_evento(op_id, "reconciliacion", f"Estado no concluyente en Belo: {respuesta.get('estado')}")
    return op


def reconciliar_pendientes(belo) -> list[Operacion]:
    """Reconcilia todas las operaciones 'desconocida' (por ejemplo, al arrancar la API)."""
    return [reconciliar(r.operacion_id, belo) for r in gestor_idempotencia.listar_desconocidas()]
