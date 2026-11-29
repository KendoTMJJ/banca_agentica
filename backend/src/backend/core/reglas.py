"""Motor de reglas (CONTRATOS §5).

Código determinista: sin LLM, sin red, sin aleatoriedad. Mismas entradas, misma salida.
Los textos externos (motivo, descripciones de cobros) NUNCA se leen aquí: solo
tipo, montos, monedas, cuentas y destinos.

"Lo comprometido cuenta": para presupuesto, duplicados y topes se suman también las
operaciones que esperan aprobación, están aprobadas o en curso, no solo las ejecutadas.
Así, varias operaciones que pasan una por una no pueden romper las reglas juntas.
"""

from datetime import datetime
from decimal import ROUND_DOWN, ROUND_UP, Decimal

from pydantic import BaseModel, Field

from backend import config
from backend.core.db import conexion
from backend.core.modelos import (
    CUENTAS_AHORRO,
    MONEDAS_DOLAR,
    Decision,
    EstadoOperacion,
    Ingreso,
    Moneda,
    Operacion,
    Reglas,
    Saldo,
    TipoDecision,
    TipoOperacion,
    ahora,
    calcular_porcentaje,
    cuenta_operativa,
)
from backend.core.operaciones import listar_operaciones

PREFIJO_COMERCIO = "comercio:"
PREFIJO_TARJETA = "tarjeta:"
# OBSOLETO (alias temporal): los impuestos van a la alcancía del mandato
# (ReglasIngresos.alcancia_impuestos). Queda para el código viejo y para CUENTAS_PROTEGIDAS.
CUENTA_IMPUESTOS = "reserva_impuestos"
# Dinero apartado: nada automático lo usa como origen.
CUENTAS_PROTEGIDAS = {CUENTA_IMPUESTOS} | CUENTAS_AHORRO

# Los meses se cuentan en hora de Argentina (UTC−3, sin horario de verano).
def zona_local():
    """La zona horaria del mandato (ZONA_HORARIA en backend/.env): define "hoy" y "este mes"."""
    return config.zona_horaria()


# USDC es un dólar digital: para comparar límites se toma 1 USDC = 1 USD.
EQUIVALENTES = {Moneda.USDC: Moneda.USD}

ESTADOS_COMPROMETIDOS = {
    EstadoOperacion.REQUIERE_APROBACION,  # la persona podría aprobarla
    EstadoOperacion.APROBADA,
    EstadoOperacion.EJECUTANDO,
    # Esperan a la persona en Belo: la plata sigue en la cuenta, pero ya tiene dueño
    # (un pago no puede usar la de los impuestos mientras ella no la movió a la alcancía).
    EstadoOperacion.ESPERANDO_CONFIRMACION,
    EstadoOperacion.ESPERANDO_PERSONA,
    EstadoOperacion.DESCONOCIDA,  # pudo haberse ejecutado: se cuenta por las dudas
    EstadoOperacion.EJECUTADA,
}
ESTADOS_SIN_EJECUTAR = ESTADOS_COMPROMETIDOS - {EstadoOperacion.EJECUTADA}


class ContextoEvaluacion(BaseModel):
    """Datos que el motor necesita además de la operación. Lo arma el NÚCLEO con
    contexto_desde_base(), leyendo la base de datos: ningún agente puede inflar
    un tope, esconder un pago anterior ni inventar un ingreso.
    """

    cotizaciones: dict[str, Decimal] = Field(default_factory=dict)  # ej. {"USD-ARS": Decimal("1150")}
    cotizacion_confiable: bool = True  # False si la cotización es anómala: el motor pregunta
    ingreso: Ingreso | None = None  # ingreso registrado del que salen impuestos y ahorro
    ingreso_ya_repartido: set[TipoOperacion] = Field(default_factory=set)  # tipos ya comprometidos de ese ingreso
    gastado_en_mes: Decimal = Decimal(0)  # pagos comprometidos del mes, en la moneda del presupuesto
    gastos_fijos_pagados: set[str] = Field(default_factory=set)  # comercios con pago comprometido este mes
    conversiones_en_curso: Decimal = Decimal(0)  # conversiones sin ejecutar, en moneda local
    salidas_en_curso: dict[str, Decimal] = Field(default_factory=dict)  # por cuenta: lo comprometido sin ejecutar
    pagos_automaticos_hoy: Decimal = Decimal(0)  # pagos auto del día, en la moneda del tope diario
    convertido_del_ingreso: Decimal = Decimal(0)  # conversiones comprometidas de ESE ingreso, en su moneda
    ahorrado_del_ingreso: Decimal = Decimal(0)  # lo ya apartado a bolsillos de ESE ingreso (sin la op evaluada)
    bolsillos_del_ingreso: set[str] = Field(default_factory=set)  # alcancías de bolsillo que ya recibieron de él
    obligaciones_del_ingreso: set[str] = Field(default_factory=set)  # alcancías de obligación ya apartadas de él


def _decision(tipo: TipoDecision, regla: str, detalle: str) -> Decision:
    return Decision(decision=tipo, regla_aplicada=regla, detalle=detalle)


def _bloquear(regla: str, detalle: str) -> Decision:
    return _decision(TipoDecision.BLOQUEADA, regla, detalle)


def _preguntar(regla: str, detalle: str) -> Decision:
    return _decision(TipoDecision.REQUIERE_APROBACION, regla, detalle)


def _auto(regla: str, detalle: str) -> Decision:
    return _decision(TipoDecision.AUTO, regla, detalle)


def convertir(monto: Decimal, de: Moneda, a: Moneda, cotizaciones: dict[str, Decimal]) -> Decimal | None:
    """Convierte con la cotización disponible. None si no hay una cotización válida (> 0)."""
    de, a = EQUIVALENTES.get(de, de), EQUIVALENTES.get(a, a)
    if de == a:
        return monto
    directa, inversa = cotizaciones.get(f"{de}-{a}"), cotizaciones.get(f"{a}-{de}")
    if directa is not None and Decimal(directa) > 0:
        return monto * Decimal(directa)
    if inversa is not None and Decimal(inversa) > 0:
        return monto / Decimal(inversa)
    return None


def nombre_comercio(destino: str) -> str:
    return destino.removeprefix(PREFIJO_COMERCIO)


def tope_conversion(
    reglas: Reglas, saldos: list[Saldo], contexto: ContextoEvaluacion, moneda_origen: Moneda
) -> Decimal | None:
    """Cuánto convertir, como máximo, para cubrir los gastos fijos en moneda local aún sin pagar.

    = (gastos fijos locales pendientes − saldo local − conversiones ya en curso) / cotización.
    Lo calcula el motor; nunca lo dicta el agente. None si no hay cotización confiable.
    """
    local = reglas.moneda_local
    pendiente = sum(
        (g.monto for g in reglas.pagos.gastos_fijos
         if g.moneda == local and g.comercio not in contexto.gastos_fijos_pagados),
        Decimal(0),
    )
    disponible_local = sum((s.disponible for s in saldos if s.moneda == local), Decimal(0))
    faltante = pendiente - disponible_local - contexto.conversiones_en_curso
    if faltante <= 0:
        return Decimal(0)
    cotizaciones = contexto.cotizaciones if contexto.cotizacion_confiable else {}
    tope = convertir(faltante, local, moneda_origen, cotizaciones)
    # Se redondea hacia arriba al centavo: el agente redondea igual y no debe quedar 0.01 corto.
    return tope.quantize(Decimal("0.01"), rounding=ROUND_UP) if tope is not None else None


def evaluar(
    operacion: Operacion,
    reglas: Reglas,
    saldos: list[Saldo],
    contexto: ContextoEvaluacion | None = None,
) -> Decision:
    """Decide una propuesta: primero las reglas del mandato y, si quedaría automática,
    el "sobre" de seguridad (colchón y tope diario), que puede convertirla en
    requiere_aprobacion pero nunca al revés."""
    contexto = contexto or ContextoEvaluacion()
    decision = _evaluar_reglas(operacion, reglas, saldos, contexto)
    if decision.decision != TipoDecision.AUTO or operacion.tipo == TipoOperacion.CONGELAR_TARJETA:
        return decision
    return _revisar_sobre_de_seguridad(operacion, reglas, saldos, contexto) or decision


def _revisar_sobre_de_seguridad(
    operacion: Operacion, reglas: Reglas, saldos: list[Saldo], contexto: ContextoEvaluacion
) -> Decision | None:
    """None si la operación respeta el colchón y el tope diario."""
    seguridad = reglas.seguridad
    cotizaciones = contexto.cotizaciones if contexto.cotizacion_confiable else {}

    # Cuentas protegidas: la reserva de impuestos y el ahorro nunca se usan solos como origen.
    if operacion.origen in CUENTAS_PROTEGIDAS:
        return _preguntar(
            "seguridad.cuenta_protegida",
            f"'{operacion.origen}' es dinero apartado: usarlo requiere tu aprobación",
        )

    # Saldo comprometido y colchón: lo que quedaría en la cuenta origen, contando lo ya
    # comprometido sin ejecutar. Sin colchón definido para la moneda, el mínimo es 0.
    saldo = next((s for s in saldos if s.cuenta == operacion.origen), None)
    if saldo is not None:
        quedaria = saldo.disponible - contexto.salidas_en_curso.get(operacion.origen, Decimal(0)) - operacion.monto
        if quedaria < 0:
            return _preguntar(
                "seguridad.saldo_comprometido",
                f"Con lo ya comprometido no alcanza el saldo de {operacion.origen}",
            )
        colchon = seguridad.colchon(operacion.moneda)
        if colchon is not None and quedaria < colchon:
            return _preguntar(
                "seguridad.colchon",
                f"Dejaría {quedaria} {operacion.moneda} en {operacion.origen}; tu mínimo es {colchon}",
            )

    # Tope diario: solo pagos a terceros (los movimientos entre cuentas propias no drenan).
    if operacion.tipo == TipoOperacion.PAGO:
        tope = seguridad.tope_diario_automatico
        monto = convertir(operacion.monto, operacion.moneda, tope.moneda, cotizaciones)
        if monto is None:
            return _preguntar("seguridad.sin_cotizacion", f"No hay cotización confiable {operacion.moneda}-{tope.moneda}")
        if contexto.pagos_automaticos_hoy + monto > tope.monto:
            return _preguntar(
                "seguridad.tope_diario",
                f"Con este pago, los pagos automáticos de hoy superarían tu tope de {tope.monto} {tope.moneda}",
            )
    return None


def _evaluar_reglas(
    operacion: Operacion,
    reglas: Reglas,
    saldos: list[Saldo],
    contexto: ContextoEvaluacion,
) -> Decision:
    """Primera regla que aplica, gana. Ante la duda: requiere_aprobacion, nunca auto."""
    contexto = contexto or ContextoEvaluacion()
    cotizaciones = contexto.cotizaciones if contexto.cotizacion_confiable else {}
    tipo = operacion.tipo

    # 1. Pago a un comercio fuera de la lista permitida.
    if tipo == TipoOperacion.PAGO and nombre_comercio(operacion.destino) not in reglas.pagos.comercios_permitidos:
        return _bloquear(
            "pagos.comercio_no_permitido",
            f"'{nombre_comercio(operacion.destino)}' no está en tus comercios permitidos",
        )

    # 2. Saldo insuficiente (todo lo que mueve dinero).
    if tipo != TipoOperacion.CONGELAR_TARJETA:
        saldo = next((s for s in saldos if s.cuenta == operacion.origen), None)
        if saldo is None:
            return _bloquear("saldo.cuenta_desconocida", f"La cuenta '{operacion.origen}' no existe")
        if saldo.moneda != operacion.moneda:
            return _bloquear(
                "saldo.moneda_distinta",
                f"La cuenta '{operacion.origen}' es en {saldo.moneda}, no en {operacion.moneda}",
            )
        if saldo.disponible < operacion.monto:
            return _bloquear(
                "saldo.insuficiente",
                f"Disponible {saldo.disponible} {saldo.moneda}, se necesitan {operacion.monto}",
            )

    if tipo == TipoOperacion.PAGO:
        # 2b. Gasto fijo: no se paga dos veces en el mes y el monto debe coincidir.
        comercio = nombre_comercio(operacion.destino)
        gasto = reglas.pagos.gasto_fijo(comercio)
        if gasto is not None:
            if comercio in contexto.gastos_fijos_pagados:
                return _bloquear(
                    "pagos.gasto_ya_pagado", f"'{comercio}' ya tiene un pago este mes (hecho o en curso)"
                )
            if (operacion.monto, operacion.moneda) != (gasto.monto, gasto.moneda):
                return _preguntar(
                    "pagos.monto_distinto_al_gasto_fijo",
                    f"Tu gasto fijo de '{comercio}' es {gasto.monto} {gasto.moneda}, "
                    f"no {operacion.monto} {operacion.moneda}",
                )

        # 3. Supera el límite sin aprobación.
        limite = reglas.pagos.limite_sin_aprobacion
        monto_en_limite = convertir(operacion.monto, operacion.moneda, limite.moneda, cotizaciones)
        if monto_en_limite is None:
            return _preguntar("pagos.sin_cotizacion", f"No hay cotización confiable {operacion.moneda}-{limite.moneda}")
        if monto_en_limite > limite.monto:
            return _preguntar(
                "pagos.limite_sin_aprobacion",
                f"{operacion.monto} {operacion.moneda} supera tu límite de {limite.monto} {limite.moneda}",
            )

        # 4. Haría superar el presupuesto mensual (contando lo ya comprometido).
        presupuesto = reglas.pagos.presupuesto_mensual
        monto_en_presupuesto = convertir(operacion.monto, operacion.moneda, presupuesto.moneda, cotizaciones)
        if monto_en_presupuesto is None:
            return _preguntar(
                "pagos.sin_cotizacion", f"No hay cotización confiable {operacion.moneda}-{presupuesto.moneda}"
            )
        if contexto.gastado_en_mes + monto_en_presupuesto > presupuesto.monto:
            return _preguntar(
                "pagos.presupuesto_mensual",
                f"Con lo ya comprometido superaría tu presupuesto de {presupuesto.monto} {presupuesto.moneda}",
            )
        return _auto("pagos.dentro_de_limites", "Comercio permitido, dentro del límite y del presupuesto")

    # 5. Obligaciones (porcentaje exacto, cada una una vez por ingreso) y bolsillos (cada uno una
    #    vez por ingreso; entre todos, como máximo el sobrante), de un ingreso registrado y en su moneda.
    if tipo in (TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO):
        if tipo == TipoOperacion.SEPARAR_IMPUESTOS:
            regla = "ingresos.porcentaje_impuestos"
        else:
            regla = "ingresos.porcentaje_ahorro"
        ingreso = contexto.ingreso
        if ingreso is None:
            return _preguntar(regla, "No está asociada a un ingreso registrado")
        if operacion.moneda != ingreso.moneda:
            return _bloquear(
                "ingresos.moneda_distinta",
                f"El ingreso fue en {ingreso.moneda}, no en {operacion.moneda}",
            )
        if tipo == TipoOperacion.SEPARAR_IMPUESTOS:
            obligacion = reglas.ingresos.obligacion_de_alcancia(operacion.destino)
            if obligacion is None:
                # Apartar plata a cualquier otro lado no es un pedido raro: es salirse del mandato.
                return _bloquear(
                    "ingresos.alcancia_distinta",
                    f"La alcancía '{operacion.destino}' no es de ninguna de tus obligaciones",
                )
            if operacion.destino in contexto.obligaciones_del_ingreso:
                return _bloquear("ingresos.ya_repartido", f"Ese ingreso ya tiene apartado lo de «{obligacion.nombre}»")
        else:
            bolsillo = reglas.ingresos.bolsillo_de_alcancia(operacion.destino)
            if bolsillo is None:
                return _bloquear(
                    "ingresos.alcancia_distinta",
                    f"La alcancía '{operacion.destino}' no es de ninguno de tus bolsillos",
                )
            if operacion.destino in contexto.bolsillos_del_ingreso:
                return _bloquear("ingresos.ya_repartido", f"Ese ingreso ya puso plata en tu bolsillo «{bolsillo.nombre}»")
        if tipo == TipoOperacion.SEPARAR_IMPUESTOS:
            porcentaje = obligacion.porcentaje
            esperado = calcular_porcentaje(ingreso.monto, porcentaje)
            if operacion.monto != esperado:
                return _preguntar(regla, f"Se esperaba {esperado} {ingreso.moneda} ({porcentaje}% del ingreso "
                                         f"para «{obligacion.nombre}»)")
            return _auto(regla, f"{porcentaje}% del ingreso de {ingreso.monto} {ingreso.moneda} para "
                                f"«{obligacion.nombre}», según tu regla")

        # Bolsillos: los propone el agente de reparto y la persona ya lo aprobó en la app. El motor
        # solo verifica que no use plata comprometida: entre todos, como máximo el sobrante.
        sobrante = calcular_sobrante(reglas, saldos, contexto, ingreso)
        if sobrante is None:
            return _preguntar("reparto.sin_datos", "No se pudo calcular cuánto sobra (falta el saldo o la cotización)")
        if operacion.monto > sobrante:
            return _preguntar(
                "reparto.supera_el_sobrante",
                f"Después de tus impuestos, gastos fijos y colchón sobran {sobrante} {ingreso.moneda}",
            )
        return _auto("reparto.dentro_del_sobrante", f"Dentro de lo que sobra de este ingreso ({sobrante} {ingreso.moneda})")

    # 6. Conversión: auto solo hasta lo necesario para los gastos fijos.
    if tipo == TipoOperacion.CONVERSION:
        local = reglas.moneda_local
        cuenta_destino = next((s for s in saldos if s.cuenta == operacion.destino), None)
        if operacion.moneda not in MONEDAS_DOLAR:
            return _bloquear("conversion.origen", "Belo solo convierte desde dólares (USD o USDC)")
        if operacion.moneda_destino != local or operacion.moneda == local:
            return _preguntar("conversion.moneda", f"Solo se convierte automáticamente hacia {local}")
        if cuenta_destino is None or cuenta_destino.moneda != local:
            return _preguntar("conversion.destino", f"El destino debe ser una cuenta propia en {local}")
        tope = tope_conversion(reglas, saldos, contexto, operacion.moneda)
        if tope is None:
            return _preguntar("conversion.sin_cotizacion", f"No hay cotización confiable {operacion.moneda}-{local}")
        if operacion.monto <= tope:
            return _auto(
                "conversion.gastos_fijos",
                f"Hasta {tope} {operacion.moneda}: lo que falta para tus gastos fijos del mes",
            )
        return _preguntar(
            "conversion.fuera_de_gastos_fijos",
            f"Para tus gastos fijos alcanza con {tope} {operacion.moneda}",
        )

    # 7. Congelar tarjeta: acción de protección, solo sobre una tarjeta.
    if tipo == TipoOperacion.CONGELAR_TARJETA:
        if not operacion.destino.startswith(PREFIJO_TARJETA):
            return _preguntar("riesgo.destino_invalido", "Solo se puede congelar una tarjeta")
        return _auto("riesgo.congelar_tarjeta", "Acción de protección; se avisa a la persona")

    # 8. Cualquier otro caso.
    return _preguntar("por_defecto", "Caso no contemplado por las reglas")


# ---------------------------------------------------------------- persistencia de reglas


def obtener_reglas() -> Reglas:
    """Las reglas guardadas, o las de la demo si nunca se guardaron."""
    with conexion() as con:
        fila = con.execute("SELECT datos_json FROM reglas WHERE id = 1").fetchone()
    return Reglas.model_validate_json(fila["datos_json"]) if fila else Reglas()


def mandato_configurado() -> bool:
    """¿La persona ya guardó su mandato alguna vez? (si no, se usan los valores de la demo)."""
    with conexion() as con:
        return con.execute("SELECT 1 FROM reglas WHERE id = 1").fetchone() is not None


def guardar_reglas(reglas: Reglas) -> Reglas:
    """Solo la persona cambia sus reglas (PUT /reglas). El grafo nunca debe llamar a esto."""
    with conexion() as con:
        con.execute(
            "INSERT INTO reglas (id, datos_json) VALUES (1, ?) "
            "ON CONFLICT (id) DO UPDATE SET datos_json = excluded.datos_json",
            (reglas.model_dump_json(),),
        )
    return reglas


# ---------------------------------------------------------------- contexto desde la base


def _mismo_mes(fecha: datetime, referencia: datetime) -> bool:
    fecha, referencia = fecha.astimezone(zona_local()), referencia.astimezone(zona_local())
    return (fecha.year, fecha.month) == (referencia.year, referencia.month)


def _operaciones_en(estados: set[EstadoOperacion]) -> list[Operacion]:
    return [op for estado in estados for op in listar_operaciones(estado=estado, limite=10_000)]


def es_del_mes(op: Operacion, referencia: datetime) -> bool:
    return _mismo_mes(op.ejecutado_en or op.creado_en, referencia)


def comercios_pagados_en_mes(referencia: datetime | None = None) -> set[str]:
    """Comercios con un pago comprometido (hecho, en curso o esperando aprobación) este mes."""
    referencia = referencia or ahora()
    return {
        nombre_comercio(op.destino)
        for op in _operaciones_en(ESTADOS_COMPROMETIDOS)
        if op.tipo == TipoOperacion.PAGO and es_del_mes(op, referencia)
    }


def calcular_gastado_en_mes(
    reglas: Reglas, cotizaciones: dict[str, Decimal], referencia: datetime | None = None
) -> Decimal:
    """Pagos comprometidos del mes (no solo ejecutados), en la moneda del presupuesto.

    Lanza ValueError si falta una cotización: mejor no evaluar que subestimar el gasto.
    """
    referencia = referencia or ahora()
    moneda_presupuesto = reglas.pagos.presupuesto_mensual.moneda
    total = Decimal(0)
    for op in _operaciones_en(ESTADOS_COMPROMETIDOS):
        if op.tipo != TipoOperacion.PAGO or not es_del_mes(op, referencia):
            continue
        convertido = convertir(op.monto, op.moneda, moneda_presupuesto, cotizaciones)
        if convertido is None:
            raise ValueError(f"Falta la cotización {op.moneda}-{moneda_presupuesto}")
        total += convertido
    return total


def calcular_conversiones_en_curso(reglas: Reglas, cotizaciones: dict[str, Decimal]) -> Decimal:
    """Conversiones aprobadas o pendientes que todavía no llegaron al saldo, en moneda local."""
    total = Decimal(0)
    for op in _operaciones_en(ESTADOS_SIN_EJECUTAR):
        if op.tipo != TipoOperacion.CONVERSION:
            continue
        convertido = convertir(op.monto, op.moneda, reglas.moneda_local, cotizaciones)
        if convertido is None:
            raise ValueError(f"Falta la cotización {op.moneda}-{reglas.moneda_local}")
        total += convertido
    return total


def calcular_sobrante(
    reglas: Reglas, saldos: list[Saldo], contexto: ContextoEvaluacion, ingreso: Ingreso
) -> Decimal | None:
    """Lo que sobra de un ingreso después de lo obligatorio: lo único que el agente de reparto
    puede proponer ahorrar. Lo calcula el núcleo; nunca lo dicta el agente.

    Es el menor de dos límites:
    - Lo que deja el ingreso: su monto − los impuestos del mandato (siempre, aunque la persona no
      los haya movido todavía) − lo ya convertido de él − lo ya apartado a otros bolsillos.
    - Lo que queda libre en su cuenta: saldo − lo comprometido sin ejecutar − gastos fijos en esa
      moneda todavía sin pagar − lo que falta convertir para los gastos en moneda local − colchón.

    None si no se puede calcular (sin saldo de la cuenta o sin cotización para los gastos locales).
    """
    moneda = ingreso.moneda
    cuenta = cuenta_operativa(moneda)
    saldo = next((s.disponible for s in saldos if s.cuenta == cuenta), None)
    if saldo is None:
        return None
    falta_convertir = tope_conversion(reglas, saldos, contexto, moneda) if moneda != reglas.moneda_local else Decimal(0)
    if falta_convertir is None:
        return None
    gastos_misma_moneda = sum(
        (g.monto for g in reglas.pagos.gastos_fijos
         if g.moneda == moneda and g.comercio not in contexto.gastos_fijos_pagados),
        Decimal(0),
    )
    colchon = reglas.seguridad.colchon(moneda) or Decimal(0)
    por_saldo = saldo - contexto.salidas_en_curso.get(cuenta, Decimal(0)) - gastos_misma_moneda - falta_convertir - colchon
    impuestos = reglas.ingresos.apartado_obligatorio(ingreso.monto)
    por_ingreso = ingreso.monto - impuestos - contexto.convertido_del_ingreso - contexto.ahorrado_del_ingreso
    return max(min(por_saldo, por_ingreso), Decimal(0)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def convertido_del_ingreso(ingreso_id: str, excluir_op: str | None = None) -> Decimal:
    """Conversiones comprometidas o ejecutadas de un ingreso (en su moneda)."""
    return sum(
        (op.monto for op in _operaciones_en(ESTADOS_COMPROMETIDOS)
         if op.ingreso_id == ingreso_id and op.id != excluir_op and op.tipo == TipoOperacion.CONVERSION),
        Decimal(0),
    )


def ahorro_del_ingreso(ingreso_id: str, excluir_op: str | None = None) -> tuple[Decimal, set[str]]:
    """Lo apartado a bolsillos de un ingreso (comprometido o ejecutado) y a qué alcancías fue."""
    total, destinos = Decimal(0), set()
    for op in _operaciones_en(ESTADOS_COMPROMETIDOS):
        if op.ingreso_id == ingreso_id and op.id != excluir_op and op.tipo == TipoOperacion.AHORRO_RENDIMIENTO:
            total += op.monto
            destinos.add(op.destino)
    return total, destinos


def obligaciones_del_ingreso(ingreso_id: str, excluir_op: str | None = None) -> set[str]:
    """Alcancías de obligación que ya tienen apartado (comprometido o hecho) de un ingreso."""
    return {
        op.destino
        for op in _operaciones_en(ESTADOS_COMPROMETIDOS)
        if op.ingreso_id == ingreso_id and op.id != excluir_op and op.tipo == TipoOperacion.SEPARAR_IMPUESTOS
    }


def tipos_repartidos_del_ingreso(ingreso_id: str, excluir_op: str | None = None) -> set[TipoOperacion]:
    """Impuestos/ahorro ya comprometidos para un ingreso (sin contar la operación evaluada)."""
    return {
        op.tipo
        for op in _operaciones_en(ESTADOS_COMPROMETIDOS)
        if op.ingreso_id == ingreso_id and op.id != excluir_op
        and op.tipo in (TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO)
    }


def calcular_salidas_en_curso() -> dict[str, Decimal]:
    """Por cuenta origen: dinero comprometido que todavía no salió (aún no se refleja en el saldo)."""
    salidas: dict[str, Decimal] = {}
    for op in _operaciones_en(ESTADOS_SIN_EJECUTAR):
        if op.tipo != TipoOperacion.CONGELAR_TARJETA:
            salidas[op.origen] = salidas.get(op.origen, Decimal(0)) + op.monto
    return salidas


def _mismo_dia(fecha: datetime, referencia: datetime) -> bool:
    return fecha.astimezone(zona_local()).date() == referencia.astimezone(zona_local()).date()


def calcular_pagos_automaticos_hoy(
    reglas: Reglas, cotizaciones: dict[str, Decimal], referencia: datetime | None = None
) -> Decimal:
    """Pagos que el motor aprobó SOLO (decisión auto) en el día de `referencia`, en la moneda
    del tope diario. Los que aprobó la persona no cuentan: ya pasaron por ella.

    Lanza ValueError si falta una cotización: mejor no evaluar que subestimar.
    """
    referencia = referencia or ahora()
    moneda_tope = reglas.seguridad.tope_diario_automatico.moneda
    total = Decimal(0)
    for op in _operaciones_en(ESTADOS_COMPROMETIDOS):
        if op.tipo != TipoOperacion.PAGO or op.decision != TipoDecision.AUTO:
            continue
        if not _mismo_dia(op.decidido_en or op.creado_en, referencia):
            continue
        convertido = convertir(op.monto, op.moneda, moneda_tope, cotizaciones)
        if convertido is None:
            raise ValueError(f"Falta la cotización {op.moneda}-{moneda_tope}")
        total += convertido
    return total


def contexto_desde_base(
    reglas: Reglas,
    cotizaciones: dict[str, Decimal],
    ingreso: Ingreso | None = None,
    operacion_id: str | None = None,
    cotizacion_confiable: bool = True,
    referencia: datetime | None = None,
    cotizaciones_para_totales: dict[str, Decimal] | None = None,
    pagos_fuera: list | None = None,
) -> ContextoEvaluacion:
    """Arma el contexto con datos de la base, no con lo que diga el agente.

    `cotizaciones` (las de la moneda local del mandato) son las que usa el motor para DECIDIR.
    `cotizaciones_para_totales` solo sirve para SUMAR lo ya comprometido, que puede incluir
    operaciones en otra moneda si la persona cambió de país (p. ej. pagos en ARS y ahora un
    mandato en COP). Por defecto son las mismas.

    `pagos_fuera` (``core.historial.PagoFuera``): gastos fijos que la persona ya pagó este mes por
    su cuenta en Belo. Cuentan como pagados (no se pagan dos veces) y suman al presupuesto.
    """
    totales = cotizaciones_para_totales or cotizaciones
    pagos_fuera = pagos_fuera or []
    gastado_fuera = Decimal(0)
    moneda_presupuesto = reglas.pagos.presupuesto_mensual.moneda
    for pago in pagos_fuera:
        convertido = convertir(pago.monto, Moneda(pago.moneda), moneda_presupuesto, totales)
        if convertido is None:
            raise ValueError(f"Falta la cotización {pago.moneda}-{moneda_presupuesto}")
        gastado_fuera += convertido
    ahorrado, bolsillos = ahorro_del_ingreso(ingreso.id, operacion_id) if ingreso else (Decimal(0), set())
    return ContextoEvaluacion(
        cotizaciones=cotizaciones,
        cotizacion_confiable=cotizacion_confiable,
        ingreso=ingreso,
        ingreso_ya_repartido=tipos_repartidos_del_ingreso(ingreso.id, operacion_id) if ingreso else set(),
        gastado_en_mes=calcular_gastado_en_mes(reglas, totales, referencia) + gastado_fuera,
        gastos_fijos_pagados=comercios_pagados_en_mes(referencia) | {p.comercio for p in pagos_fuera},
        conversiones_en_curso=calcular_conversiones_en_curso(reglas, totales),
        salidas_en_curso=calcular_salidas_en_curso(),
        pagos_automaticos_hoy=calcular_pagos_automaticos_hoy(reglas, totales, referencia),
        convertido_del_ingreso=convertido_del_ingreso(ingreso.id, operacion_id) if ingreso else Decimal(0),
        ahorrado_del_ingreso=ahorrado,
        bolsillos_del_ingreso=bolsillos,
        obligaciones_del_ingreso=obligaciones_del_ingreso(ingreso.id, operacion_id) if ingreso else set(),
    )
