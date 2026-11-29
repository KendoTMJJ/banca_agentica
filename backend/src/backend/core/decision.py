"""Puntos de entrada para decidir y aprobar operaciones.

- Los agentes llaman a decidir_operacion(op_id): solo entregan el id.
  Reglas, saldos, cotización, ingreso registrado, gasto del mes y lo ya comprometido
  los obtiene el núcleo. Ningún agente puede inflar un tope ni inventar un ingreso.
- La API llama a aprobar_operacion() / rechazar_operacion() cuando decide la persona.
"""

import threading
from decimal import Decimal
from typing import NamedTuple

from backend import config
from backend.belo import ErrorBeloNoDisponible, obtener_belo
from backend.core._llaves import LLAVE_MOTOR, LLAVE_PERSONA
from backend.core.bitacora import registrar_evento
from backend.core.historial import pagos_fuera_actuales
from backend.core.ingresos import obtener_ingreso
from backend.core.maquina_estados import aplicar_decision, transicionar
from backend.core.modelos import (
    EstadoOperacion,
    Ingreso,
    Moneda,
    Operacion,
    OperacionInvalida,
    Reglas,
    Saldo,
    TipoOperacion,
    TransicionInvalida,
)
from backend.core.operaciones import listar_operaciones, obtener_operacion
from backend.core.reglas import (
    EQUIVALENTES,
    ContextoEvaluacion,
    calcular_sobrante,
    contexto_desde_base,
    es_del_mes,
    evaluar,
    nombre_comercio,
    obtener_reglas,
    tope_conversion,
)


def _respaldo_por_moneda() -> dict[Moneda, Decimal]:
    """Tasas de respaldo de backend/.env (COTIZACION_RESPALDO_<MONEDA>). NUNCA se tratan como
    confiables salvo que el equipo lo permita (PERMITIR_COTIZACION_RESPALDO=true)."""
    return {Moneda(m): tasa for m, tasa in config.cotizaciones_respaldo().items()}


RESPALDO_POR_MONEDA = _respaldo_por_moneda()   # compatibilidad: el valor al arrancar


def cotizaciones_respaldo(moneda_local: Moneda = Moneda.ARS) -> dict[str, Decimal]:
    return {f"USD-{moneda_local}": _respaldo_por_moneda()[Moneda(moneda_local)]}


COTIZACIONES_RESPALDO = cotizaciones_respaldo(Moneda.ARS)  # compatibilidad


def respaldo_todas_las_monedas() -> dict[str, Decimal]:
    """Solo para SUMAR lo ya comprometido en otras monedas (nunca para decidir)."""
    return {f"USD-{moneda}": valor for moneda, valor in _respaldo_por_moneda().items()}

def rangos_razonables() -> dict[str, tuple[Decimal, Decimal]]:
    """Rango razonable por par (COTIZACION_RANGO_<MONEDA> en backend/.env). Fuera de él la cotización
    se considera anómala y el motor pide aprobación en vez de aprobar solo."""
    return {f"USD-{m}": rango for m, rango in config.rangos_razonables().items()}


RANGOS_RAZONABLES = rangos_razonables()   # compatibilidad: el valor al arrancar


class Cotizacion(NamedTuple):
    cotizaciones: dict[str, Decimal]
    confiable: bool
    fuente: str  # "api" | "respaldo" | "sin_metodo" | "invalida"


def permitir_respaldo() -> bool:
    """Interruptor explícito (p. ej. para la demo sin internet)."""
    return config.permitir_cotizacion_respaldo()


def cotizacion_es_confiable(cotizaciones: dict[str, Decimal]) -> bool:
    for par, valor in cotizaciones.items():
        # NaN, sNaN e infinito no se pueden comparar (Decimal lanza InvalidOperation): se descartan antes.
        if not isinstance(valor, Decimal) or not valor.is_finite():
            return False
        minimo, maximo = rangos_razonables().get(par, (Decimal(0), None))
        if valor <= 0 or valor < minimo or (maximo is not None and valor > maximo):
            return False
    return True


def obtener_cotizaciones(belo, moneda_local: Moneda | str = Moneda.ARS) -> Cotizacion:
    """Cotización USD → moneda local de Belo, con su procedencia.

    Solo es confiable si viene de la API ("fuente": "api") y está en el rango de ese par.
    El respaldo (o un cliente sin obtener_cotizacion) solo cuenta como confiable si se
    permite explícitamente. Una respuesta rota nunca es confiable.
    """
    moneda_local = Moneda(moneda_local)
    par = f"USD-{moneda_local}"
    respaldo = cotizaciones_respaldo(moneda_local)
    consultar = getattr(belo, "obtener_cotizacion", None)
    if consultar is None:
        return Cotizacion(respaldo, permitir_respaldo(), "sin_metodo")
    try:
        respuesta = consultar("USD", moneda_local.value)
        cotizaciones = {par: Decimal(str(respuesta["tasa"]))}
        fuente = str(respuesta.get("fuente", "desconocida"))
    except (KeyError, TypeError, AttributeError, ArithmeticError, ValueError, ErrorBeloNoDisponible):
        # Respuesta rota o Belo sin responder la cotización: se sigue, pero nada que dependa
        # de ella se aprueba solo.
        return Cotizacion(respaldo, False, "invalida")
    en_rango = cotizacion_es_confiable(cotizaciones)
    if fuente == "api":
        return Cotizacion(cotizaciones, en_rango, fuente)
    return Cotizacion(cotizaciones, en_rango and permitir_respaldo(), fuente)


def _avisar_cotizacion(op_id: str, cotizacion: Cotizacion) -> None:
    """Si no se usó una cotización real de la API, la persona lo ve en la bitácora."""
    if cotizacion.fuente == "api" and cotizacion.confiable:
        return
    par, tasa = next(iter(cotizacion.cotizaciones.items()))
    efecto = (
        "aceptada por configuración del equipo" if cotizacion.confiable
        else "no verificada: lo que dependa de ella pide tu aprobación"
    )
    registrar_evento(op_id, "cotizacion", f"Cotización {par} {tasa} (fuente: {cotizacion.fuente}), {efecto}")


def contexto_del_nucleo(reglas: Reglas, cotizaciones: dict[str, Decimal], *, confiable: bool,
                        ingreso: Ingreso | None = None, operacion_id: str | None = None,
                        belo=None) -> ContextoEvaluacion:
    """EL lugar donde se arma el contexto: lo usan el motor y tope_conversion_actual().

    Con ``belo`` se suman los gastos fijos que la persona ya pagó este mes por su cuenta
    (``core.historial.pagos_fuera_actuales``): no se pagan dos veces.

    Lo ya comprometido en otra moneda (cambio de país en el mes) se suma con un valor aproximado;
    la moneda local del mandato usa la cotización indicada.
    """
    return contexto_desde_base(
        reglas, cotizaciones, ingreso=ingreso, operacion_id=operacion_id, cotizacion_confiable=confiable,
        cotizaciones_para_totales={**respaldo_todas_las_monedas(), **cotizaciones},
        pagos_fuera=pagos_fuera_actuales(reglas, belo) if belo is not None else None,
    )


class TopeConversion(NamedTuple):
    """Cuánto convertir como máximo ahora y con qué datos se calculó (para que el agente avise)."""

    tope: Decimal | None                  # USD; None si no se pudo calcular
    tasa: Decimal | None                  # moneda de origen → local usada en el cálculo
    cotizacion: Cotizacion                # la que dio Belo (fuente y confiabilidad reales)
    salidas_en_curso: dict[str, Decimal]  # por cuenta: lo comprometido sin ejecutar
    falta_cotizacion: bool = False        # no se pudo sumar lo comprometido del mes


def tope_conversion_actual(reglas: Reglas, saldos: list[Saldo], belo=None,
                           moneda_origen: Moneda = Moneda.USD) -> TopeConversion:
    """El tope de conversión de ahora, calculado igual que lo calcula el motor (un solo cálculo).

    Sin cotización confiable se calcula con la de respaldo, para poder proponer la conversión;
    el motor igual pedirá aprobación (conversion.sin_cotizacion), porque decide con la real.
    Los agentes usan esto y nunca arman su propio contexto (lo vigila test_arquitectura).
    """
    cotizacion = obtener_cotizaciones(belo or obtener_belo(), reglas.moneda_local)
    cotizaciones = cotizacion.cotizaciones if cotizacion.confiable else cotizaciones_respaldo(reglas.moneda_local)
    # USDC es un dólar digital: cotiza como USD (EQUIVALENTES).
    tasa = cotizaciones.get(f"{EQUIVALENTES.get(moneda_origen, moneda_origen)}-{reglas.moneda_local}")
    if tasa is None:
        return TopeConversion(None, None, cotizacion, {})
    try:
        contexto = contexto_del_nucleo(reglas, cotizaciones, confiable=True, belo=belo or obtener_belo())
    except ValueError:
        return TopeConversion(None, tasa, cotizacion, {}, falta_cotizacion=True)
    return TopeConversion(tope_conversion(reglas, saldos, contexto, moneda_origen), tasa, cotizacion,
                          contexto.salidas_en_curso)


class Sobrante(NamedTuple):
    """Cuánto sobra de un ingreso ahora y con qué datos se calculó (para que el agente avise)."""

    monto: Decimal | None          # en la moneda del ingreso; None si no se pudo calcular
    moneda: Moneda | None
    cotizacion: Cotizacion | None  # la que dio Belo (None si no hacía falta leerla)
    motivo: str | None = None      # por qué no se pudo calcular


def sobrante_actual(ingreso_id: str, reglas: Reglas, saldos: list[Saldo], belo=None) -> Sobrante:
    """El sobrante de un ingreso, calculado igual que lo calcula el motor (un solo cálculo).

    Sin cotización confiable se calcula con la de respaldo para poder proponer; el motor igual
    decide con la real. Los agentes usan esto y nunca arman su propio contexto.
    """
    ingreso = obtener_ingreso(ingreso_id)
    if ingreso is None:
        return Sobrante(None, None, None, "el ingreso no está registrado")
    cotizacion = obtener_cotizaciones(belo or obtener_belo(), reglas.moneda_local)
    cotizaciones = cotizacion.cotizaciones if cotizacion.confiable else cotizaciones_respaldo(reglas.moneda_local)
    try:
        contexto = contexto_del_nucleo(reglas, cotizaciones, confiable=True, ingreso=ingreso,
                                       belo=belo or obtener_belo())
    except ValueError:
        return Sobrante(None, ingreso.moneda, cotizacion, "falta una cotización para sumar lo comprometido del mes")
    monto = calcular_sobrante(reglas, saldos, contexto, ingreso)
    motivo = None if monto is not None else "falta el saldo de la cuenta o la cotización"
    return Sobrante(monto, ingreso.moneda, cotizacion, motivo)


_candado_motor = threading.Lock()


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
    # El motor decide de a una operación: leer lo comprometido y aplicar la decisión es un solo
    # paso. Sin esto, dos flujos simultáneos podían aprobar 'auto' el mismo gasto fijo y pagarlo
    # dos veces (cada uno veía al otro todavía en 'propuesta'). Vale para un proceso: correr la
    # API con un solo worker.
    with _candado_motor:
        return _decidir(op_id, belo)


def _decidir(op_id: str, belo) -> Operacion:
    operacion = obtener_operacion(op_id)
    if operacion.estado != EstadoOperacion.PROPUESTA:
        return operacion  # otra corrida la decidió mientras esperaba el candado
    belo = belo or obtener_belo()
    reglas = obtener_reglas()
    try:
        saldos = [Saldo(**s) for s in belo.obtener_saldos()]
    except (ErrorBeloNoDisponible, OSError) as error:
        # Sin saldos no se puede decidir: la propuesta queda en 'propuesta' y se puede retomar.
        registrar_evento(op_id, "error", "Belo no respondió al leer los saldos; la propuesta queda sin decidir")
        raise ErrorBeloNoDisponible("No se pudieron leer los saldos de Belo; reintentar más tarde") from error
    cotizacion = obtener_cotizaciones(belo, reglas.moneda_local)
    cotizaciones = cotizacion.cotizaciones
    if not cotizacion.confiable:
        # Los totales del mes se calculan con el respaldo para no caerse; como el contexto
        # queda marcado "no confiable", el motor igual pide aprobación en lo que dependa de ella.
        cotizaciones = cotizaciones_respaldo(reglas.moneda_local)
    _avisar_cotizacion(op_id, cotizacion)
    ingreso = obtener_ingreso(operacion.ingreso_id) if operacion.ingreso_id else None
    contexto = contexto_del_nucleo(reglas, cotizaciones, confiable=cotizacion.confiable,
                                   ingreso=ingreso, operacion_id=op_id, belo=belo)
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
    with _candado_motor:   # mismo candado que el motor: revisar duplicados y aprobar es un solo paso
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
