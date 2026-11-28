"""Puntos de entrada para decidir y aprobar operaciones.

- Los agentes llaman a decidir_operacion(op_id): solo entregan el id.
  Reglas, saldos, cotización, ingreso registrado, gasto del mes y lo ya comprometido
  los obtiene el núcleo. Ningún agente puede inflar un tope ni inventar un ingreso.
- La API llama a aprobar_operacion() / rechazar_operacion() cuando decide la persona.
"""

import os
from decimal import Decimal
from typing import NamedTuple

from backend.belo import ErrorBeloNoDisponible, obtener_belo
from backend.core._llaves import LLAVE_MOTOR, LLAVE_PERSONA
from backend.core.bitacora import registrar_evento
from backend.core.ingresos import obtener_ingreso
from backend.core.maquina_estados import aplicar_decision, transicionar
from backend.core.modelos import (
    EstadoOperacion,
    Operacion,
    OperacionInvalida,
    Saldo,
    TipoOperacion,
    TransicionInvalida,
)
from backend.core.operaciones import listar_operaciones, obtener_operacion
from backend.core.reglas import (
    contexto_desde_base,
    es_del_mes,
    evaluar,
    nombre_comercio,
    obtener_reglas,
)

# Valor fijo para calcular totales cuando no hay cotización utilizable. NUNCA se trata
# como confiable salvo que el equipo lo permita (PERMITIR_COTIZACION_RESPALDO=true).
COTIZACIONES_RESPALDO = {"USD-ARS": Decimal("1150.00")}

# Rango razonable por par. Fuera de él la cotización se considera anómala (dato corrupto,
# error de la API) y el motor pide aprobación en vez de aprobar solo.
RANGOS_RAZONABLES = {"USD-ARS": (Decimal(300), Decimal(10000))}


class Cotizacion(NamedTuple):
    cotizaciones: dict[str, Decimal]
    confiable: bool
    fuente: str  # "api" | "respaldo" | "sin_metodo" | "invalida"


def permitir_respaldo() -> bool:
    """Interruptor explícito (p. ej. para la demo sin internet)."""
    return os.getenv("PERMITIR_COTIZACION_RESPALDO", "false").strip().lower() in {"1", "true", "si", "sí"}


def cotizacion_es_confiable(cotizaciones: dict[str, Decimal]) -> bool:
    for par, valor in cotizaciones.items():
        # NaN, sNaN e infinito no se pueden comparar (Decimal lanza InvalidOperation): se descartan antes.
        if not isinstance(valor, Decimal) or not valor.is_finite():
            return False
        minimo, maximo = RANGOS_RAZONABLES.get(par, (Decimal(0), None))
        if valor <= 0 or valor < minimo or (maximo is not None and valor > maximo):
            return False
    return True


def obtener_cotizaciones(belo) -> Cotizacion:
    """Cotización de Belo con su procedencia.

    Solo es confiable si viene de la API ("fuente": "api") y está en rango. El respaldo
    (o un cliente sin obtener_cotizacion) solo cuenta como confiable si se permite
    explícitamente. Una respuesta rota nunca es confiable.
    """
    consultar = getattr(belo, "obtener_cotizacion", None)
    if consultar is None:
        return Cotizacion(dict(COTIZACIONES_RESPALDO), permitir_respaldo(), "sin_metodo")
    try:
        respuesta = consultar("USD", "ARS")
        cotizaciones = {"USD-ARS": Decimal(str(respuesta["tasa"]))}
        fuente = str(respuesta.get("fuente", "desconocida"))
    except (KeyError, TypeError, AttributeError, ArithmeticError, ValueError, ErrorBeloNoDisponible):
        # Respuesta rota o Belo sin responder la cotización: se sigue, pero nada que dependa
        # de ella se aprueba solo.
        return Cotizacion(dict(COTIZACIONES_RESPALDO), False, "invalida")
    en_rango = cotizacion_es_confiable(cotizaciones)
    if fuente == "api":
        return Cotizacion(cotizaciones, en_rango, fuente)
    return Cotizacion(cotizaciones, en_rango and permitir_respaldo(), fuente)


def _avisar_cotizacion(op_id: str, cotizacion: Cotizacion) -> None:
    """Si no se usó una cotización real de la API, la persona lo ve en la bitácora."""
    if cotizacion.fuente == "api" and cotizacion.confiable:
        return
    tasa = cotizacion.cotizaciones.get("USD-ARS")
    efecto = (
        "aceptada por configuración del equipo" if cotizacion.confiable
        else "no verificada: lo que dependa de ella pide tu aprobación"
    )
    registrar_evento(op_id, "cotizacion", f"Cotización USD-ARS {tasa} (fuente: {cotizacion.fuente}), {efecto}")


def decidir_operacion(op_id: str, belo=None) -> Operacion:
    """Evalúa la propuesta con datos del núcleo y la lleva al estado que decidió el motor.

    Idempotente: si la operación ya fue decidida (por ejemplo, una corrida anterior del
    grafo la reutilizó), la devuelve tal cual, sin volver a evaluarla.

    Si Belo no responde al leer los saldos, lanza ErrorBeloNoDisponible: la operación
    queda en 'propuesta' (con aviso en la bitácora) y se puede volver a decidir después.
    Si solo falla la cotización, se sigue sin ella: lo que dependa de la cotización pide aprobación.
    """
    operacion = obtener_operacion(op_id)
    if operacion.estado != EstadoOperacion.PROPUESTA:
        return operacion
    belo = belo or obtener_belo()
    reglas = obtener_reglas()
    try:
        saldos = [Saldo(**s) for s in belo.obtener_saldos()]
    except (ErrorBeloNoDisponible, OSError) as error:
        # Sin saldos no se puede decidir: la propuesta queda en 'propuesta' y se puede retomar.
        registrar_evento(op_id, "error", "Belo no respondió al leer los saldos; la propuesta queda sin decidir")
        raise ErrorBeloNoDisponible("No se pudieron leer los saldos de Belo; reintentar más tarde") from error
    cotizacion = obtener_cotizaciones(belo)
    cotizaciones = cotizacion.cotizaciones
    if not cotizacion.confiable:
        # Los totales del mes se calculan con el respaldo para no caerse; como el contexto
        # queda marcado "no confiable", el motor igual pide aprobación en lo que dependa de ella.
        cotizaciones = dict(COTIZACIONES_RESPALDO)
    _avisar_cotizacion(op_id, cotizacion)
    ingreso = obtener_ingreso(operacion.ingreso_id) if operacion.ingreso_id else None
    contexto = contexto_desde_base(
        reglas, cotizaciones, ingreso=ingreso, operacion_id=op_id, cotizacion_confiable=cotizacion.confiable
    )
    decision = evaluar(operacion, reglas, saldos, contexto)
    try:
        return aplicar_decision(op_id, decision, llave=LLAVE_MOTOR)
    except TransicionInvalida:
        actual = obtener_operacion(op_id)
        if actual.estado != EstadoOperacion.PROPUESTA:
            return actual  # otra corrida la decidió al mismo tiempo
        raise


# ---------------------------------------------------------------- decisiones de la persona


def _gasto_fijo_ya_en_curso(op: Operacion) -> bool:
    """¿Otro pago del mismo gasto fijo ya fue aprobado o ejecutado este mes?"""
    comercio = nombre_comercio(op.destino)
    if op.tipo != TipoOperacion.PAGO or obtener_reglas().pagos.gasto_fijo(comercio) is None:
        return False
    activos = (EstadoOperacion.APROBADA, EstadoOperacion.EJECUTANDO,
               EstadoOperacion.DESCONOCIDA, EstadoOperacion.EJECUTADA)
    return any(
        otra.id != op.id and otra.tipo == TipoOperacion.PAGO
        and nombre_comercio(otra.destino) == comercio and es_del_mes(otra, op.creado_en)
        for estado in activos
        for otra in listar_operaciones(estado=estado, limite=10_000)
    )


def _mensaje_persona(accion: str, aprobado_por: str, comentario: str | None) -> str:
    return f"{accion} por {aprobado_por}" + (f": {comentario}" if comentario else "")


def aprobar_operacion(op_id: str, aprobado_por: str = "persona", comentario: str | None = None) -> Operacion:
    """La persona aprueba (lo llama SOLO la API). Queda en la bitácora quién aprobó.

    Se revalida que no haya otro pago del mismo gasto fijo en curso.
    Lanza OperacionInvalida (HTTP 409) si aprobarla causaría un pago duplicado,
    y TransicionInvalida (HTTP 409) si ya fue decidida.
    """
    op = obtener_operacion(op_id)
    if _gasto_fijo_ya_en_curso(op):
        raise OperacionInvalida(
            f"Ya hay otro pago de '{nombre_comercio(op.destino)}' aprobado este mes; rechaza esta operación"
        )
    return transicionar(
        op_id, EstadoOperacion.REQUIERE_APROBACION, EstadoOperacion.APROBADA,
        mensaje=_mensaje_persona("aprobada", aprobado_por, comentario), llave=LLAVE_PERSONA,
    )


def rechazar_operacion(op_id: str, aprobado_por: str = "persona", comentario: str | None = None) -> Operacion:
    """La persona rechaza (lo llama SOLO la API)."""
    return transicionar(
        op_id, EstadoOperacion.REQUIERE_APROBACION, EstadoOperacion.RECHAZADA,
        mensaje=_mensaje_persona("rechazada", aprobado_por, comentario), llave=LLAVE_PERSONA,
    )
