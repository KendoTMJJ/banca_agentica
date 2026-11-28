"""Ejecución segura de una operación aprobada (CONTRATOS §6, algoritmo del ejecutor).

El ejecutor de LangGraph (agentes/ejecutor.py) solo necesita llamar a ejecutar_operacion():
el núcleo se encarga de verificar el estado, reservar la clave, ejecutar una sola vez
y dejar el resultado guardado antes de devolver el control al grafo.
"""

from collections.abc import Callable

from backend.belo import ErrorBeloNoDisponible
from backend.core.idempotencia import gestor_idempotencia
from backend.core.maquina_estados import transicionar
from backend.core.modelos import EstadoOperacion, Operacion, TransicionInvalida
from backend.core.operaciones import obtener_operacion


def iniciar_ejecucion(op_id: str) -> Operacion | None:
    """Prepara la ejecución. Devuelve la operación SOLO si este proceso debe llamar a Belo.

    None significa "no llames a Belo": no está aprobada, otro proceso la tomó,
    o ya se ejecutó antes.
    """
    op = obtener_operacion(op_id)
    if op.estado != EstadoOperacion.APROBADA:
        return None
    gestor_idempotencia.reservar_operacion(op)  # 'pendiente' (o la reserva existente)
    try:
        op = transicionar(op_id, EstadoOperacion.APROBADA, EstadoOperacion.EJECUTANDO)
    except TransicionInvalida:
        return None  # otro proceso ganó la transición
    if not gestor_idempotencia.marcar_procesando(op.clave_idempotencia):
        return None
    return op


def registrar_respuesta(op_id: str, respuesta: dict) -> Operacion:
    """Belo respondió: éxito o error de negocio (confirmado que no se ejecutó)."""
    op = obtener_operacion(op_id)
    if respuesta.get("ok"):
        gestor_idempotencia.marcar_completada(
            op.clave_idempotencia, respuesta.get("referencia_externa"), respuesta
        )
        return transicionar(
            op_id, EstadoOperacion.EJECUTANDO, EstadoOperacion.EJECUTADA, resultado=respuesta
        )
    gestor_idempotencia.marcar_fallida(op.clave_idempotencia, str(respuesta.get("error")))
    return transicionar(
        op_id, EstadoOperacion.EJECUTANDO, EstadoOperacion.FALLIDA,
        mensaje=f"Belo rechazó la operación: {respuesta.get('error')}", resultado=respuesta,
    )


def registrar_sin_respuesta(op_id: str) -> Operacion:
    """Timeout o caída: NO es un fallo. Queda 'desconocida' para reconciliar."""
    op = obtener_operacion(op_id)
    gestor_idempotencia.marcar_desconocida(op.clave_idempotencia)
    return transicionar(
        op_id, EstadoOperacion.EJECUTANDO, EstadoOperacion.DESCONOCIDA,
        mensaje="Belo no respondió; se verificará antes de cualquier reintento",
    )


def ejecutar_operacion(op_id: str, llamar_belo: Callable[[Operacion], dict]) -> Operacion:
    """Ejecuta una operación aprobada como máximo una vez.

    `llamar_belo` recibe la operación y hace la llamada de escritura a Belo usando
    op.clave_idempotencia. Ejemplo:
        ejecutar_operacion(op.id, lambda op: belo.mover_entre_cuentas(
            op.origen, op.destino, str(op.monto), op.moneda.value, op.clave_idempotencia))
    """
    op = iniciar_ejecucion(op_id)
    if op is None:
        return obtener_operacion(op_id)
    try:
        respuesta = llamar_belo(op)
    except ErrorBeloNoDisponible:
        return registrar_sin_respuesta(op_id)
    except Exception:
        # Cualquier error inesperado durante la llamada: no sabemos si Belo la procesó.
        registrar_sin_respuesta(op_id)
        raise
    return registrar_respuesta(op_id, respuesta)
