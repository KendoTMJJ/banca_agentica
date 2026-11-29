"""Reconciliación y recuperación tras cortes (CONTRATOS §6).

Un timeout no dice si Belo procesó o no. En vez de reintentar a ciegas, se le pregunta a Belo
por la transacción (el id de la cotización, guardado antes de confirmar) y se actúa según la
respuesta: completada → ejecutada; no existe o fallida → fallida; espera la aprobación de la
persona → esperando_confirmacion (la cierra el verificador).
"""

from backend.belo import ErrorBeloNoDisponible
from backend.core.bitacora import registrar_evento
from backend.core.idempotencia import gestor_idempotencia
from backend.core.maquina_estados import transicionar
from backend.core.modelos import (
    EstadoEjecucion,
    EstadoOperacion,
    Operacion,
    TransicionInvalida,
)
from backend.core.operaciones import listar_operaciones, obtener_operacion

EJECUTANDO, DESCONOCIDA = EstadoOperacion.EJECUTANDO, EstadoOperacion.DESCONOCIDA


def clave_en_belo(op: Operacion) -> str:
    """Por qué id preguntarle a Belo: el de la transacción cotizada (guardado ANTES de confirmar).

    Belo no conoce nuestra clave de idempotencia; solo se usa si la operación nunca tuvo un id
    de Belo (ejecuciones de un paso, de antes de las dos fases).
    """
    reserva = gestor_idempotencia.obtener_estado(op.clave_idempotencia)
    if reserva and reserva.referencia_externa:
        return reserva.referencia_externa
    return str((op.resultado or {}).get("id_belo") or op.clave_idempotencia)


def reconciliar(op_id: str, belo) -> Operacion:
    """Resuelve una operación 'desconocida'. Si Belo no responde, la deja igual."""
    op = obtener_operacion(op_id)
    if op.estado != DESCONOCIDA:
        return op

    clave = clave_en_belo(op)
    try:
        respuesta = belo.consultar_operacion(clave)
    except ErrorBeloNoDisponible:
        registrar_evento(op_id, "reconciliacion", "Belo sigue sin responder; se reintentará la consulta")
        return op

    try:
        if respuesta.get("encontrada") and respuesta.get("estado") == "completada":
            resultado = respuesta.get("resultado") or {}
            gestor_idempotencia.marcar_completada(
                op.clave_idempotencia, resultado.get("referencia_externa"), resultado
            )
            return transicionar(
                op_id, DESCONOCIDA, EstadoOperacion.EJECUTADA,
                mensaje="Belo confirma que se procesó una sola vez", resultado=resultado,
            )
        if respuesta.get("encontrada") and respuesta.get("estado") == "esperando_aprobacion":
            # El timeout fue al confirmar, pero Belo sí le pidió la aprobación a la persona.
            return transicionar(
                op_id, DESCONOCIDA, EstadoOperacion.ESPERANDO_CONFIRMACION,
                mensaje="Belo recibió la confirmación: espera que la persona la apruebe",
                resultado={**(op.resultado or {}), "id_belo": clave},
            )
        if not respuesta.get("encontrada"):
            gestor_idempotencia.marcar_fallida(op.clave_idempotencia, "no_procesada_en_belo")
            return transicionar(
                op_id, DESCONOCIDA, EstadoOperacion.FALLIDA,
                mensaje="Belo confirma que NO se procesó; no se movió dinero",
            )
    except TransicionInvalida:
        return obtener_operacion(op_id)  # otra reconciliación simultánea ya la resolvió

    registrar_evento(op_id, "reconciliacion", f"Estado no concluyente en Belo: {respuesta.get('estado')}")
    return op


def reconciliar_pendientes(belo) -> list[Operacion]:
    """Reconcilia todas las operaciones 'desconocida'."""
    return [reconciliar(r.operacion_id, belo) for r in gestor_idempotencia.listar_desconocidas()]


def recuperar_interrumpidas() -> list[Operacion]:
    """Ordena las operaciones que quedaron en 'ejecutando' por un corte del proceso.

    SOLO al arrancar el backend: con el sistema corriendo, 'ejecutando' es normal.
    Nunca reintenta: lo que pudo haber llegado a Belo queda 'desconocida' para reconciliar.
    """
    recuperadas = []
    for op in listar_operaciones(estado=EJECUTANDO, limite=10_000):
        reserva = gestor_idempotencia.obtener_estado(op.clave_idempotencia)
        estado = reserva.estado if reserva else EstadoEjecucion.PENDIENTE
        try:
            if estado == EstadoEjecucion.PENDIENTE:
                # Belo solo se llama después de 'procesando': aquí nunca se llamó.
                if reserva:
                    gestor_idempotencia.marcar_fallida(op.clave_idempotencia, "interrumpida_antes_de_belo")
                op = transicionar(op.id, EJECUTANDO, EstadoOperacion.FALLIDA,
                                  mensaje="Se interrumpió antes de llamar a Belo; no se movió dinero")
            elif estado in (EstadoEjecucion.PROCESANDO, EstadoEjecucion.DESCONOCIDA):
                gestor_idempotencia.marcar_desconocida(op.clave_idempotencia)
                op = transicionar(op.id, EJECUTANDO, DESCONOCIDA,
                                  mensaje="Se interrumpió durante la llamada a Belo; se verificará")
            elif estado == EstadoEjecucion.COMPLETADA:
                op = transicionar(op.id, EJECUTANDO, EstadoOperacion.EJECUTADA,
                                  mensaje="Belo ya la había confirmado", resultado=reserva.resultado)
            elif estado == EstadoEjecucion.FALLIDA:
                op = transicionar(op.id, EJECUTANDO, EstadoOperacion.FALLIDA,
                                  mensaje="Belo ya la había rechazado")
        except TransicionInvalida:
            op = obtener_operacion(op.id)
        recuperadas.append(op)
    return recuperadas


def recuperar_al_arrancar(belo) -> list[Operacion]:
    """Llamar una vez al iniciar la API: ordena las interrumpidas y reconcilia las desconocidas."""
    recuperar_interrumpidas()
    return reconciliar_pendientes(belo)
