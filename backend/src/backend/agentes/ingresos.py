"""Agente de ingresos.

Ante un ingreso registrado por la API propone, en este orden y siempre desde la cuenta de la
moneda del ingreso (``cuenta_de_ingreso``: USD → ``cuenta_usd``, COP → ``cuenta_cop``…). Se acepta
cualquier moneda de Belo del mandato (``MONEDAS_DE_INGRESO``: USD, USDC y las 7 monedas locales):

1. ``separar_impuestos``: el porcentaje del mandato, en la moneda del ingreso, a la alcancía de
   obligación del mandato (``reglas.ingresos.obligaciones``). Nunca lo elige el plan.
2. ``conversion`` a moneda local, SOLO si el ingreso es en dólares (USD o USDC: Belo convierte
   desde dólares): lo que eligió el planificador, como máximo lo que falta para los gastos fijos
   del mes (sin bajar del colchón de la cuenta de origen); sin plan, todo eso.
   - Ingreso en la moneda local del mandato: no hace falta convertir.
   - Ingreso en otra moneda local (p. ej. ARS viviendo en COP): Belo no convierte entre monedas
     locales, así que queda en su cuenta y se avisa.

El ahorro ya no sale de aquí: después de los gastos fijos, el agente de reparto propone qué hacer
con lo que sobra y la persona lo aprueba (``agentes/reparto.py``).

Los impuestos no mueven plata por sí solos: Belo no permite mover dinero a una alcancía por
API, así que el ejecutor le deja a la persona la instrucción de hacerlo. Mientras tanto, esa plata
cuenta como comprometida y ningún pago la usa.

El orden importa: primero se aparta lo intocable (impuestos) y después se convierte, con lo
que queda del ingreso.

Plan y respaldo: el planificador (con LLM) puede dejar un ``PlanIngreso`` en ``estado["plan"]``.
Este agente valida cada elección contra el mandato y calcula los montos en Python; si no hay
plan o una elección no sirve, usa el plan de respaldo (el determinista) y lo avisa.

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

from backend.agentes.plan import DecisionPlan, PlanIngreso
from backend.belo import ErrorBeloNoDisponible, obtener_belo
from backend.core.bitacora import listar_eventos, registrar_evento
from backend.core.decision import (
    tope_conversion_actual,
)
from backend.core.modelos import (
    MONEDAS_DOLAR,
    Agente,
    ClaveReutilizada,
    Moneda,
    Operacion,
    Reglas,
    Saldo,
    TipoOperacion,
    calcular_porcentaje,
    clave_de_intencion,
    cuenta_operativa,
    normalizar_monto,
    validar_monto,
)
from backend.core.operaciones import guardar_operacion, obtener_por_clave
from backend.core.reglas import obtener_reglas

# Monedas en las que se aceptan ingresos: todas las del mandato (las que ofrece Belo como saldo).
MONEDAS_DE_INGRESO = frozenset(Moneda)
# Compatibilidad: la cuenta de un ingreso en USD. Usar ``cuenta_de_ingreso(moneda)``.
CUENTA_INGRESOS = "cuenta_usd"
TIPO_EVENTO_AVISO = "aviso"
# Lo que propone este agente por cada ingreso (el ahorro lo propone el agente de reparto).
TIPOS_DE_ESTE_AGENTE = frozenset({TipoOperacion.SEPARAR_IMPUESTOS.value, TipoOperacion.CONVERSION.value})


def cuenta_de_ingreso(moneda: Moneda) -> str | None:
    """La cuenta a la que llega un ingreso en esa moneda y de la que salen sus apartados.

    None si esa moneda no se acepta como ingreso o no tiene cuenta operativa.
    """
    if moneda not in MONEDAS_DE_INGRESO:
        return None
    return cuenta_operativa(moneda)


# ---------------------------------------------------------------- acceso a Belo: solo lectura


class LectorBelo:
    """Envuelve al cliente de Belo y deja pasar SOLO lo que este agente necesita leer.

    Cualquier otra herramienta (``enviar_pago``, ``convertir_moneda``…) lanza AttributeError:
    las escrituras las hace únicamente el ejecutor.
    """

    PERMITIDAS = frozenset({"obtener_saldos", "obtener_cotizacion", "obtener_movimientos"})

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
    def _moneda_aceptada(cls, valor: Moneda) -> Moneda:
        if cuenta_de_ingreso(valor) is None:
            aceptadas = ", ".join(sorted(m.value for m in MONEDAS_DE_INGRESO))
            raise ValueError(f"solo se procesan ingresos en: {aceptadas}")
        return valor

    @property
    def cuenta(self) -> str:
        """La cuenta del ingreso (la moneda ya se validó al crear el evento)."""
        return cuenta_de_ingreso(self.moneda)  # type: ignore[return-value]


class PropuestaIngreso(BaseModel):
    operaciones: list[Operacion]
    avisos: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- cálculo (puro, sin E/S)


def _disponible(saldos: list[Saldo], cuenta: str, moneda: Moneda) -> Decimal | None:
    saldo = next((s for s in saldos if s.cuenta == cuenta and s.moneda == moneda), None)
    return saldo.disponible if saldo else None


def _texto_porcentaje(porcentaje: Decimal) -> str:
    return format(porcentaje.normalize(), "f")


def _con_punto(texto: str) -> str:
    return texto if texto.endswith((".", "!", "?")) else f"{texto}."


def _elegir_conversion(
    decision: DecisionPlan, limite: Decimal, avisos: list[str], moneda: Moneda = Moneda.USD
) -> tuple[Decimal, str | None]:
    """(monto en la moneda del ingreso, razón del plan o None si es el respaldo).
    El respaldo convierte todo el límite."""
    valor = decision.valor
    if valor is None:
        return limite, None
    if valor > limite:
        avisos.append(
            f"El plan propuso convertir {normalizar_monto(valor)} {moneda}, más de lo permitido ahora "
            f"({limite} {moneda}): convierto {limite} {moneda}."
        )
        return limite, None
    return normalizar_monto(valor), decision.razon or None


def proponer_operaciones_ingreso(
    evento: EventoIngreso,
    reglas: Reglas,
    saldos: list[Saldo],
    thread_id: str,
    tope_conversion_usd: Decimal | None = None,
    tasa_usd_local: Decimal | None = None,
    plan: PlanIngreso | None = None,
    salidas_en_curso_usd: Decimal = Decimal(0),
) -> PropuestaIngreso:
    """Calcula las propuestas. Función pura: no lee ni escribe nada.

    Los montos están en la moneda del ingreso y salen de su cuenta (``evento.cuenta``).
    ``tope_conversion_usd`` lo calcula el núcleo (``tope_conversion_actual``); None = no convertir.
    ``salidas_en_curso_usd``: lo comprometido sin ejecutar desde la cuenta del ingreso (del núcleo).
    ``plan`` son las elecciones del planificador; None = plan de respaldo. Del plan solo se
    toman elecciones válidas: los montos siempre se calculan aquí.
    """
    base = evento.monto
    moneda, cuenta = evento.moneda, evento.cuenta
    plan = plan or PlanIngreso()
    operaciones: list[Operacion] = []
    avisos: list[str] = []

    def proponer(tipo, monto, destino, motivo, moneda_destino=None) -> None:
        operaciones.append(
            Operacion(
                thread_id=thread_id,
                agente=Agente.INGRESOS,
                tipo=tipo,
                monto=monto,
                moneda=moneda,
                moneda_destino=moneda_destino,
                origen=cuenta,
                destino=destino,
                motivo=motivo,
                ingreso_id=evento.ingreso_id,
            )
        )

    # 1. Obligaciones (impuestos, una cuota…): cada una con su porcentaje exacto, a su alcancía.
    for obligacion in reglas.ingresos.obligaciones:
        porcentaje = obligacion.porcentaje
        monto_obligacion = calcular_porcentaje(base, porcentaje)
        if monto_obligacion == 0:
            avisos.append(
                f"El {_texto_porcentaje(porcentaje)}% de este ingreso de {base} {moneda} para «{obligacion.nombre}» "
                "redondea a 0.00: no lo aparto; si llegan varios cobros así, conviene apartarlo a mano."
            )
            continue
        proponer(
            TipoOperacion.SEPARAR_IMPUESTOS,
            monto_obligacion,
            obligacion.alcancia,
            f"Aparto el {_texto_porcentaje(porcentaje)}% del ingreso de {base} {moneda} para «{obligacion.nombre}», "
            "según tu regla.",
        )

    apartado = sum((op.monto for op in operaciones), Decimal(0))

    # 2. Conversión para los gastos fijos en moneda local (Belo solo convierte desde dólares).
    local = reglas.moneda_local
    # La cuenta de la convención (cuenta_<moneda>), que es de donde salen los pagos.
    cuenta_local = next((s for s in saldos if s.cuenta == cuenta_operativa(local)), None)
    if moneda == local:
        pass  # llegó en la moneda en la que vive: no hace falta convertir
    elif moneda not in MONEDAS_DOLAR:
        avisos.append(
            f"Llegó en {moneda} y tu moneda local es {local}: Belo solo convierte desde dólares, así que "
            f"no convierto; queda en tu cuenta de {moneda}.")
    elif tope_conversion_usd is None or tasa_usd_local is None:
        pass  # sin tope no se convierte; el motivo concreto lo registra quien calculó el tope
    elif cuenta_local is None:
        avisos.append(f"No propongo conversión: no encuentro una cuenta en {local}.")
    else:
        por_ingreso = base - apartado  # nunca se convierte más de lo que deja este ingreso
        colchon = reglas.seguridad.colchon(moneda) or Decimal(0)
        saldo = _disponible(saldos, cuenta, moneda)
        # Lo que puede salir de la cuenta del ingreso sin bajar del colchón, contando lo
        # comprometido como lo cuenta el motor. Si una corrida anterior ya decidió los apartados
        # de este ingreso, se descuentan dos veces: la conversión sale más chica, nunca más grande.
        por_saldo = None if saldo is None else saldo - salidas_en_curso_usd - apartado - colchon
        limites = [tope_conversion_usd, por_ingreso] + ([por_saldo] if por_saldo is not None else [])
        limite = max(min(limites), Decimal(0))
        frena_el_saldo = por_saldo is not None and por_saldo < min(tope_conversion_usd, por_ingreso)
        if frena_el_saldo and colchon > 0:
            por_que = f"así {cuenta} no baja de tu mínimo de {colchon} {moneda}"
        elif frena_el_saldo:
            por_que = f"es lo que queda disponible en {cuenta}"
        else:
            por_que = "es lo que queda del ingreso"

        monto, razon = _elegir_conversion(plan.monto_conversion_usd, limite, avisos, moneda)
        if monto > 0:
            texto = f"Convierto {monto} {moneda} a {local} (a {tasa_usd_local} {local} por {moneda})"
            falta_todo = f"harían falta {tope_conversion_usd} {moneda}"
            if razon:
                motivo = f"{texto}: {_con_punto(razon)}"
                if monto < tope_conversion_usd:
                    motivo += f" Para cubrir todos tus gastos fijos del mes {falta_todo}."
            else:
                motivo = (
                    f"{texto} para lo que falta de tus gastos fijos del mes, descontando lo que ya "
                    "tienes y lo ya pagado."
                )
                if monto < tope_conversion_usd:
                    motivo += f" Convierto solo esto: {por_que}; para cubrir todo {falta_todo}."
            proponer(TipoOperacion.CONVERSION, monto, cuenta_local.cuenta, motivo, moneda_destino=local)
        elif limite > 0:
            # Solo se llega aquí si el plan eligió 0: es una decisión, pero queda a la vista.
            aviso = f"El plan decidió no convertir ahora (podía convertir hasta {limite} {moneda})."
            avisos.append(f"{aviso[:-1]}: {_con_punto(razon)}" if razon else aviso)
        elif tope_conversion_usd > 0 and frena_el_saldo:
            falta = f"harían falta {tope_conversion_usd} {moneda} para tus gastos fijos"
            if colchon > 0:
                avisos.append(f"No propongo conversión: {falta}, pero {cuenta} bajaría de tu mínimo de {colchon} {moneda}.")
            else:
                avisos.append(f"No propongo conversión: {falta}, pero no queda saldo disponible en {cuenta}.")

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
    belo: LectorBelo, reglas: Reglas, saldos: list[Saldo], avisos: list[str], moneda: Moneda = Moneda.USD
) -> tuple[Decimal | None, Decimal | None, Decimal]:
    """(tope en la moneda del ingreso, tasa → moneda local, salidas en curso de la cuenta del
    ingreso), calculado por el núcleo con tope_conversion_actual(): el mismo cálculo que hace el
    motor. Tope y tasa son None si no se puede convertir. Aquí solo se redactan los avisos."""
    sin_tope = None, None, Decimal(0)
    cuenta = cuenta_operativa(moneda)
    if not saldos or cuenta is None:
        return sin_tope
    calculo = tope_conversion_actual(reglas, saldos, belo, moneda_origen=moneda)
    cotizacion, tasa = calculo.cotizacion, calculo.tasa
    pedira = "propongo la conversión con la tasa de respaldo y pedirá tu aprobación"
    if cotizacion.fuente == "invalida":
        avisos.append(f"Belo no respondió la cotización o la envió con un formato inválido: {pedira}.")
    elif cotizacion.fuente != "api":
        efecto = "permitida por configuración del equipo" if cotizacion.confiable else pedira
        avisos.append(f"Solo hay cotización de respaldo ({tasa} {reglas.moneda_local} por {moneda}): {efecto}.")
    elif not cotizacion.confiable:
        avisos.append(f"La cotización de Belo está fuera del rango razonable: {pedira}.")
    if calculo.falta_cotizacion:
        avisos.append("Falta una cotización para calcular lo ya comprometido del mes.")
    if calculo.tope is None or tasa is None:
        return sin_tope
    return calculo.tope, tasa, calculo.salidas_en_curso.get(cuenta, Decimal(0))


def _leer_plan(datos, avisos: list[str]) -> PlanIngreso | None:
    """El plan del planificador (``estado["plan"]``), o None para usar el respaldo."""
    if datos is None:
        return None
    if isinstance(datos, BaseModel):
        datos = datos.model_dump()
    try:
        return PlanIngreso.model_validate(datos)
    except ValidationError:
        avisos.append("El plan del planificador llegó con un formato inválido: uso el plan de respaldo.")
        return None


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
    # Solo los tipos de este agente: el ahorro del ingreso lo crea el agente de reparto.
    propuestas = {op.clave_idempotencia for op in operaciones}
    claves = [clave_de_intencion(TipoOperacion.CONVERSION.value, "", ingreso_id)] + [
        clave_de_intencion(TipoOperacion.SEPARAR_IMPUESTOS.value, "", ingreso_id, o.alcancia)
        for o in obtener_reglas().ingresos.obligaciones]
    for clave in claves:
        if clave in propuestas:
            continue
        previa = obtener_por_clave(clave)
        if previa is not None and all(g.id != previa.id for g in guardadas):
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
    """Nodo de LangGraph. Lee ``estado["evento"]``, ``estado["plan"]`` (opcional) y el
    ``thread_id`` de la configuración.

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
    plan = _leer_plan(estado.get("plan"), avisos)
    reglas = obtener_reglas()
    belo = LectorBelo(obtener_belo())
    saldos = _leer_saldos(belo, avisos)
    # Solo un ingreso en dólares se convierte: para el resto no hace falta (ni sirve) el tope.
    tope, tasa, salidas_usd = (_calcular_tope(belo, reglas, saldos, avisos, evento.moneda)
                               if evento.moneda in MONEDAS_DOLAR and evento.moneda != reglas.moneda_local
                               else (None, None, Decimal(0)))

    propuesta = proponer_operaciones_ingreso(evento, reglas, saldos, thread_id, tope, tasa, plan, salidas_usd)
    avisos.extend(propuesta.avisos)

    guardadas = _guardar(propuesta.operaciones, evento.ingreso_id, avisos)
    if guardadas and avisos:
        _avisar_en_bitacora(guardadas[0].id, avisos)
    return {
        "ids_operaciones": [op.id for op in guardadas],
        "errores": [f"ingresos: {aviso}" for aviso in avisos],
    }
