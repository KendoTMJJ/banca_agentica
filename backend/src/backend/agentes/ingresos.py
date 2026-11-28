"""Agente de ingresos.

Ante un ingreso en USD registrado por la API propone, en este orden:

1. ``separar_impuestos``: el porcentaje de la regla, a ``reserva_impuestos``.
2. ``ahorro_rendimiento``: el porcentaje de la regla, a ``reglas.ingresos.destino_ahorro``.
3. ``conversion`` USD → moneda local: solo lo que falta para los gastos fijos del mes.

El orden importa: primero se aparta lo intocable (impuestos y ahorro) y después se
convierte, con lo que queda del ingreso.

Este agente solo PROPONE. Decide el núcleo (``decidir_operacion``), que arma su propio
contexto desde la base: aunque el agente se equivocara, no puede inflar un tope ni
inventar un ingreso. Aquí no hay LLM: todos los montos salen de las reglas y de
``Decimal``. Los textos externos del evento (``cliente``, ``descripcion``) no se usan
para calcular ni para redactar el ``motivo``.
"""

from decimal import Decimal
from typing import Literal

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field, ValidationError, field_validator

from backend.belo import ErrorBeloNoDisponible, obtener_belo
from backend.core.bitacora import listar_eventos, registrar_evento
from backend.core.decision import obtener_cotizaciones
from backend.core.modelos import (
    TIPOS_POR_INGRESO,
    Agente,
    ClaveReutilizada,
    Moneda,
    Operacion,
    Reglas,
    Saldo,
    TipoOperacion,
    calcular_porcentaje,
    clave_de_intencion,
    validar_monto,
)
from backend.core.operaciones import guardar_operacion, obtener_por_clave
from backend.core.reglas import (
    CUENTA_IMPUESTOS,
    contexto_desde_base,
    obtener_reglas,
    tope_conversion,
)

CUENTA_INGRESOS = "cuenta_usd"
TIPO_EVENTO_AVISO = "aviso"


# ---------------------------------------------------------------- acceso a Belo: solo lectura


class LectorBelo:
    """Envuelve al cliente de Belo y deja pasar SOLO lo que este agente necesita leer.

    Cualquier otra herramienta (``enviar_pago``, ``convertir_moneda``…) lanza AttributeError:
    las escrituras las hace únicamente el ejecutor.
    """

    PERMITIDAS = frozenset({"obtener_saldos", "obtener_cotizacion"})

    def __init__(self, cliente) -> None:
        self._cliente = cliente

    def __getattr__(self, nombre: str):
        if nombre not in self.PERMITIDAS:
            raise AttributeError(f"El agente de ingresos solo lee de Belo: '{nombre}' no está permitido")
        return getattr(self._cliente, nombre)


# ---------------------------------------------------------------- entrada y salida


class EventoIngreso(BaseModel):
    """``{"tipo": "ingreso", ingreso_id, cliente, monto, moneda, descripcion?}``.

    ``ingreso_id`` es el registro que hizo la API: el núcleo valida impuestos y ahorro contra
    ESE registro, y la clave de idempotencia sale de él (una propuesta por tipo y por ingreso).
    """

    tipo: Literal["ingreso"]
    ingreso_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    cliente: str  # no confiable: no se usa
    monto: Decimal
    moneda: Moneda
    descripcion: str = ""  # no confiable: no se usa

    @field_validator("monto", mode="before")
    @classmethod
    def _sin_float(cls, valor):
        if isinstance(valor, float):
            # ValueError (no TypeError): es la que Pydantic convierte en ValidationError.
            raise ValueError("el monto debe llegar como string o Decimal, nunca float")  # noqa: TRY004
        return valor

    @field_validator("monto")
    @classmethod
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        # La misma validación que el núcleo: positivo, finito y sin más de 2 decimales (nunca redondea).
        return validar_monto(valor)

    @field_validator("moneda")
    @classmethod
    def _solo_usd(cls, valor: Moneda) -> Moneda:
        if valor != Moneda.USD:
            raise ValueError("por ahora solo se procesan ingresos en USD (llegan a cuenta_usd)")
        return valor


class PropuestaIngreso(BaseModel):
    operaciones: list[Operacion]
    avisos: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- cálculo (puro, sin E/S)


def _disponible(saldos: list[Saldo], cuenta: str, moneda: Moneda) -> Decimal | None:
    saldo = next((s for s in saldos if s.cuenta == cuenta and s.moneda == moneda), None)
    return saldo.disponible if saldo else None


def _texto_porcentaje(porcentaje: Decimal) -> str:
    return format(porcentaje.normalize(), "f")


def proponer_operaciones_ingreso(
    evento: EventoIngreso,
    reglas: Reglas,
    saldos: list[Saldo],
    thread_id: str,
    tope_conversion_usd: Decimal | None = None,
    tasa_usd_local: Decimal | None = None,
) -> PropuestaIngreso:
    """Calcula las propuestas. Función pura: no lee ni escribe nada.

    ``tope_conversion_usd`` lo calcula el núcleo (``tope_conversion``); None = no convertir.
    """
    base = evento.monto
    operaciones: list[Operacion] = []
    avisos: list[str] = []

    def proponer(tipo, monto, destino, motivo, moneda_destino=None) -> None:
        operaciones.append(
            Operacion(
                thread_id=thread_id,
                agente=Agente.INGRESOS,
                tipo=tipo,
                monto=monto,
                moneda=Moneda.USD,
                moneda_destino=moneda_destino,
                origen=CUENTA_INGRESOS,
                destino=destino,
                motivo=motivo,
                ingreso_id=evento.ingreso_id,
            )
        )

    # 1. Impuestos.
    porcentaje = reglas.ingresos.porcentaje_impuestos
    impuestos = calcular_porcentaje(base, porcentaje)
    if impuestos > 0:
        proponer(
            TipoOperacion.SEPARAR_IMPUESTOS,
            impuestos,
            CUENTA_IMPUESTOS,
            f"Aparto el {_texto_porcentaje(porcentaje)}% del ingreso de {base} USD para impuestos, "
            "según tu regla.",
        )

    # 2. Ahorro con rendimiento.
    porcentaje = reglas.ingresos.porcentaje_ahorro
    ahorro = calcular_porcentaje(base, porcentaje)
    if ahorro > 0:
        proponer(
            TipoOperacion.AHORRO_RENDIMIENTO,
            ahorro,
            reglas.ingresos.destino_ahorro,
            f"Aparto el {_texto_porcentaje(porcentaje)}% del ingreso de {base} USD para tu ahorro "
            "con rendimiento, según tu regla.",
        )

    apartado = sum((op.monto for op in operaciones), Decimal(0))

    # 3. Conversión para los gastos fijos en moneda local.
    local = reglas.moneda_local
    cuenta_local = next((s for s in saldos if s.moneda == local), None)
    if tope_conversion_usd is None or tasa_usd_local is None:
        pass  # sin tope no se convierte; el motivo concreto lo registra quien calculó el tope
    elif cuenta_local is None:
        avisos.append(f"No propongo conversión: no encuentro una cuenta en {local}.")
    else:
        restante = base - apartado  # nunca se convierte más de lo que deja este ingreso
        saldo_usd = _disponible(saldos, CUENTA_INGRESOS, Moneda.USD)
        if saldo_usd is not None:
            restante = min(restante, saldo_usd - apartado)
        monto = min(tope_conversion_usd, restante)
        if monto > 0:
            motivo = (
                f"Convierto {monto} USD a {local} (a {tasa_usd_local} {local} por USD) para lo que "
                f"falta de tus gastos fijos del mes, descontando lo que ya tienes y lo ya pagado."
            )
            if monto < tope_conversion_usd:
                motivo += f" Es lo que queda del ingreso; para cubrir todo harían falta {tope_conversion_usd} USD."
            proponer(TipoOperacion.CONVERSION, monto, cuenta_local.cuenta, motivo, moneda_destino=local)

    return PropuestaIngreso(operaciones=operaciones, avisos=avisos)


# ---------------------------------------------------------------- lecturas del nodo


def _leer_saldos(belo: LectorBelo, avisos: list[str]) -> list[Saldo]:
    try:
        return [Saldo.model_validate(s) for s in belo.obtener_saldos()]
    except ErrorBeloNoDisponible:
        avisos.append("Belo no respondió los saldos.")
    except (ValidationError, TypeError, KeyError):
        avisos.append("Belo devolvió saldos con un formato inesperado.")
    return []


def _calcular_tope(
    belo: LectorBelo, reglas: Reglas, saldos: list[Saldo], avisos: list[str]
) -> tuple[Decimal | None, Decimal | None]:
    """(tope en USD, tasa USD→local) con las mismas funciones que usa el motor. (None, None) si no se puede."""
    if not saldos:
        return None, None
    # El núcleo nunca lanza aquí: ante Belo caído o una respuesta rota devuelve fuente="invalida".
    # Se leen los campos por nombre para no depender del orden de la tupla.
    cotizacion = obtener_cotizaciones(belo)
    tasa = cotizacion.cotizaciones.get(f"{Moneda.USD}-{reglas.moneda_local}")
    if cotizacion.fuente == "invalida":
        avisos.append("Belo no respondió la cotización o la envió con un formato inválido.")
    elif cotizacion.fuente != "api":
        efecto = "permitida por configuración del equipo" if cotizacion.confiable else "no propongo conversión"
        avisos.append(f"Solo hay cotización de respaldo ({tasa} {reglas.moneda_local} por USD): {efecto}.")
    elif not cotizacion.confiable:
        avisos.append(f"La cotización de Belo ({tasa}) está fuera del rango razonable: no propongo conversión.")
    if not cotizacion.confiable:
        return None, None
    try:
        contexto = contexto_desde_base(reglas, cotizacion.cotizaciones, cotizacion_confiable=True)
    except ValueError:
        avisos.append("Falta una cotización para calcular lo ya comprometido del mes.")
        return None, None
    return tope_conversion(reglas, saldos, contexto, Moneda.USD), tasa


# ---------------------------------------------------------------- escrituras del nodo (solo propuestas)


def _guardar(operaciones: list[Operacion], ingreso_id: str, avisos: list[str]) -> list[Operacion]:
    """Guarda las propuestas de forma idempotente (la clave sale del ingreso).

    - Si otra corrida ya creó la misma propuesta, ``guardar_operacion`` devuelve la existente.
    - Si existe con otros datos (por ejemplo, cambió la cotización), se mantiene la original.
    - Se incluyen las propuestas de este ingreso que esta corrida ya no generó, para que
      ninguna quede huérfana en ``propuesta``.
    """
    guardadas: list[Operacion] = []
    for op in operaciones:
        try:
            guardadas.append(guardar_operacion(op))
        except ClaveReutilizada:
            existente = obtener_por_clave(op.clave_idempotencia)
            if existente is not None:
                avisos.append(f"Ya había una propuesta de {op.tipo.value} para este ingreso; se mantiene la original.")
                guardadas.append(existente)
    propuestos = {op.tipo for op in operaciones}
    for tipo in sorted(TIPOS_POR_INGRESO - propuestos):
        previa = obtener_por_clave(clave_de_intencion(tipo, "", ingreso_id))
        if previa is not None:
            guardadas.append(previa)
    return guardadas


def _avisar_en_bitacora(operacion_id: str, avisos: list[str]) -> None:
    """Deja los avisos en la bitácora de la primera propuesta, sin repetirlos si el nodo se reejecuta."""
    ya_registrados = {
        e.mensaje for e in listar_eventos(limite=1000, operacion_id=operacion_id) if e.tipo == TIPO_EVENTO_AVISO
    }
    for aviso in avisos:
        mensaje = f"ingresos: {aviso}"
        if mensaje not in ya_registrados:
            registrar_evento(operacion_id, TIPO_EVENTO_AVISO, mensaje)


# ---------------------------------------------------------------- nodo del grafo


def nodo_ingresos(estado: dict, config: RunnableConfig) -> dict:
    """Nodo de LangGraph. Lee ``estado["evento"]`` y el ``thread_id`` de la configuración.

    Devuelve solo lo NUEVO; el estado del grafo debe acumular con reductores:
    ``ids_operaciones: Annotated[list[str], operator.add]`` y ``errores: Annotated[list[str], operator.add]``.
    Después, el nodo de reglas llama a ``decidir_operacion(op_id)`` por cada id.
    """
    thread_id = config["configurable"]["thread_id"]
    try:
        evento = EventoIngreso.model_validate(estado.get("evento"))
    except ValidationError as error:
        campos = ", ".join(".".join(str(p) for p in e["loc"]) or "evento" for e in error.errors())
        return {"ids_operaciones": [], "errores": [f"ingresos: evento inválido ({campos}); no propongo nada"]}

    avisos: list[str] = []
    reglas = obtener_reglas()
    belo = LectorBelo(obtener_belo())
    saldos = _leer_saldos(belo, avisos)
    tope, tasa = _calcular_tope(belo, reglas, saldos, avisos)

    propuesta = proponer_operaciones_ingreso(evento, reglas, saldos, thread_id, tope, tasa)
    avisos.extend(propuesta.avisos)

    guardadas = _guardar(propuesta.operaciones, evento.ingreso_id, avisos)
    if guardadas and avisos:
        _avisar_en_bitacora(guardadas[0].id, avisos)
    return {
        "ids_operaciones": [op.id for op in guardadas],
        "errores": [f"ingresos: {aviso}" for aviso in avisos],
    }
