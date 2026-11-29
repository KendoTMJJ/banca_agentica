"""Ejecución segura de una operación aprobada (CONTRATOS §6, algoritmo del ejecutor).

El ejecutor de LangGraph (agentes/ejecutor.py) solo dice QUÉ llamar en Belo: el núcleo se
encarga de verificar el estado, reservar la clave, ejecutar una sola vez y dejar el resultado
guardado antes de devolver el control al grafo.

Belo escribe en dos pasos (ver belo/cliente.py), así que hay dos caminos:

- ``ejecutar_en_dos_fases``: cotizar (no mueve nada) → guardar el id de Belo → confirmar
  (Belo le pide a la persona que apruebe) → ``esperando_confirmacion``.
- ``esperar_a_la_persona``: el MCP no mueve plata a una alcancía; queda la instrucción para la
  persona → ``esperando_persona``.

En los dos casos, después el verificador lee Belo y pasa la operación a ``ejecutada`` o
``fallida``. ``ejecutar_operacion`` (un solo paso) queda por compatibilidad.
"""

from collections.abc import Callable
from decimal import Decimal

from backend.belo import ErrorBeloNoDisponible, ErrorBeloRechazo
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


# ---------------------------------------------------------------- Belo en dos pasos


def con_precio(cotizacion: dict) -> dict:
    """La cotización con ``precio`` (moneda destino por unidad de origen). Belo real puede no
    devolverlo: si trae ``monto`` y ``monto_destino``, se calcula y se marca ``precio_calculado``."""
    if not isinstance(cotizacion, dict) or cotizacion.get("precio") not in (None, ""):
        return cotizacion
    try:
        origen, destino = Decimal(str(cotizacion["monto"])), Decimal(str(cotizacion["monto_destino"]))
    except (KeyError, ArithmeticError, ValueError, TypeError):
        return cotizacion
    if origen <= 0 or destino <= 0:
        return cotizacion
    return {**cotizacion, "precio": str((destino / origen).quantize(Decimal("0.0001"))), "precio_calculado": True}


def ejecutar_en_dos_fases(
    op_id: str,
    cotizar: Callable[[Operacion], dict],
    confirmar: Callable[[Operacion, dict], dict],
) -> Operacion:
    """Conversión o pago en Belo: cotizar → confirmar, como máximo una vez.

    1. ``cotizar(op)`` devuelve la transacción cotizada (con su ``id`` de Belo). No mueve dinero,
       así que si Belo no responde (``ErrorBeloNoDisponible``) o falla algo inesperado, la
       operación sigue ``aprobada`` y la excepción sube: se puede volver a intentar.
       Si Belo dice que no (``ErrorBeloRechazo``) la operación queda ``fallida``.
    2. Se reserva la ejecución y se guarda el id de Belo ANTES de confirmar.
    3. ``confirmar(op, cotizacion)``: Belo le pide a la persona que apruebe → ``esperando_confirmacion``.
       Timeout o caída → ``desconocida`` (no es un fallo y nunca se reintenta a ciegas).
       Rechazo de Belo → ``fallida``.

    Si la operación no está ``aprobada`` (ya en curso, esperando o terminada), no llama a Belo y
    devuelve su estado actual.
    """
    op = obtener_operacion(op_id)
    if op.estado != EstadoOperacion.APROBADA:
        return op

    rechazo: ErrorBeloRechazo | None = None
    try:
        cotizacion = cotizar(op)
    except ErrorBeloRechazo as error:
        cotizacion, rechazo = None, error

    op = iniciar_ejecucion(op_id)
    if op is None:
        return obtener_operacion(op_id)  # otro proceso la tomó: nada que hacer
    if rechazo is not None:
        return registrar_respuesta(op_id, {"ok": False, "error": str(rechazo)})

    id_belo = str(cotizacion["id"])
    gestor_idempotencia.guardar_referencia(op.clave_idempotencia, id_belo, {"cotizacion": cotizacion})
    try:
        confirmacion = confirmar(op, cotizacion)
    except ErrorBeloNoDisponible:
        return registrar_sin_respuesta(op_id)
    except ErrorBeloRechazo as error:
        return registrar_respuesta(op_id, {"ok": False, "error": str(error), "id_belo": id_belo})
    except Exception:
        # Error inesperado durante la confirmación: no sabemos si Belo la registró.
        registrar_sin_respuesta(op_id)
        raise

    confirmacion = confirmacion if isinstance(confirmacion, dict) else {}
    if confirmacion.get("estado") == "fallida":
        return registrar_respuesta(
            op_id, {"ok": False, "error": confirmacion.get("motivo") or "fallida_en_belo", "id_belo": id_belo}
        )
    return transicionar(
        op_id, EstadoOperacion.EJECUTANDO, EstadoOperacion.ESPERANDO_CONFIRMACION,
        mensaje="Belo le pidió a la persona que apruebe la operación",
        resultado={
            "id_belo": id_belo,
            "link": confirmacion.get("link"),
            "vence_aprobacion": confirmacion.get("vence_aprobacion"),
            "cotizacion": con_precio(cotizacion),
            "confirmacion": confirmacion,
        },
    )


def esperar_a_la_persona(op_id: str, instruccion: dict) -> Operacion:
    """Impuestos y ahorro: Belo no permite mover plata a una alcancía por API.

    No llama a Belo. Reserva la ejecución (una sola vez) y deja la operación en
    ``esperando_persona`` con la instrucción (cuánto mover, a qué alcancía y con qué saldo
    comparar después). El verificador la resuelve cuando ve el dinero en la alcancía.
    Si no está ``aprobada``, devuelve su estado actual sin tocarla.
    """
    op = iniciar_ejecucion(op_id)
    if op is None:
        return obtener_operacion(op_id)
    return transicionar(
        op_id, EstadoOperacion.EJECUTANDO, EstadoOperacion.ESPERANDO_PERSONA,
        mensaje=str(instruccion.get("texto") or "Espera a que la persona mueva el dinero a su alcancía"),
        resultado={"instruccion": instruccion},
    )
