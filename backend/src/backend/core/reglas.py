"""Motor de reglas (CONTRATOS §5).

Código determinista: sin LLM, sin red, sin aleatoriedad. Mismas entradas, misma salida.
Los textos externos (motivo, descripciones de cobros) NUNCA se leen aquí: solo
tipo, montos, monedas, cuentas y destinos.

"Lo comprometido cuenta": para presupuesto, duplicados y topes se suman también las
operaciones que esperan aprobación, están aprobadas o en curso, no solo las ejecutadas.
Así, varias operaciones que pasan una por una no pueden romper las reglas juntas.
"""

from datetime import datetime, timedelta, timezone
from decimal import ROUND_UP, Decimal

from pydantic import BaseModel, Field

from backend.core.db import conexion
from backend.core.modelos import (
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
    normalizar_monto,
)
from backend.core.operaciones import listar_operaciones

PREFIJO_COMERCIO = "comercio:"
PREFIJO_TARJETA = "tarjeta:"
CUENTA_IMPUESTOS = "reserva_impuestos"

# Los meses se cuentan en hora de Argentina (UTC−3, sin horario de verano).
ZONA_LOCAL = timezone(timedelta(hours=-3), "ART")

# USDC es un dólar digital: para comparar límites se toma 1 USDC = 1 USD.
EQUIVALENTES = {Moneda.USDC: Moneda.USD}

ESTADOS_COMPROMETIDOS = {
    EstadoOperacion.REQUIERE_APROBACION,  # la persona podría aprobarla
    EstadoOperacion.APROBADA,
    EstadoOperacion.EJECUTANDO,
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

    # 5. Impuestos y ahorro: porcentaje exacto de un ingreso registrado, en su moneda, una sola vez.
    if tipo in (TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO):
        if tipo == TipoOperacion.SEPARAR_IMPUESTOS:
            porcentaje, destino, nombre = reglas.ingresos.porcentaje_impuestos, CUENTA_IMPUESTOS, "impuestos"
        else:
            porcentaje, destino, nombre = reglas.ingresos.porcentaje_ahorro, reglas.ingresos.destino_ahorro, "ahorro"
        regla = f"ingresos.porcentaje_{nombre}"
        ingreso = contexto.ingreso
        if ingreso is None:
            return _preguntar(regla, "No está asociada a un ingreso registrado")
        if tipo in contexto.ingreso_ya_repartido:
            return _bloquear("ingresos.ya_repartido", f"Ese ingreso ya tiene su {nombre} apartado")
        if operacion.moneda != ingreso.moneda:
            return _bloquear(
                "ingresos.moneda_distinta",
                f"El ingreso fue en {ingreso.moneda}, no en {operacion.moneda}",
            )
        if operacion.destino != destino:
            return _preguntar(regla, f"El destino debería ser '{destino}'")
        esperado = normalizar_monto(ingreso.monto * porcentaje / Decimal(100))
        if operacion.monto != esperado:
            return _preguntar(regla, f"Se esperaba {esperado} {ingreso.moneda} ({porcentaje}% del ingreso)")
        return _auto(regla, f"{porcentaje}% del ingreso de {ingreso.monto} {ingreso.moneda}, según tu regla")

    # 6. Conversión: auto solo hasta lo necesario para los gastos fijos.
    if tipo == TipoOperacion.CONVERSION:
        local = reglas.moneda_local
        cuenta_destino = next((s for s in saldos if s.cuenta == operacion.destino), None)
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
    fecha, referencia = fecha.astimezone(ZONA_LOCAL), referencia.astimezone(ZONA_LOCAL)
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


def tipos_repartidos_del_ingreso(ingreso_id: str, excluir_op: str | None = None) -> set[TipoOperacion]:
    """Impuestos/ahorro ya comprometidos para un ingreso (sin contar la operación evaluada)."""
    return {
        op.tipo
        for op in _operaciones_en(ESTADOS_COMPROMETIDOS)
        if op.ingreso_id == ingreso_id and op.id != excluir_op
        and op.tipo in (TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO)
    }


def contexto_desde_base(
    reglas: Reglas,
    cotizaciones: dict[str, Decimal],
    ingreso: Ingreso | None = None,
    operacion_id: str | None = None,
    cotizacion_confiable: bool = True,
    referencia: datetime | None = None,
) -> ContextoEvaluacion:
    """Arma el contexto con datos de la base, no con lo que diga el agente."""
    return ContextoEvaluacion(
        cotizaciones=cotizaciones,
        cotizacion_confiable=cotizacion_confiable,
        ingreso=ingreso,
        ingreso_ya_repartido=tipos_repartidos_del_ingreso(ingreso.id, operacion_id) if ingreso else set(),
        gastado_en_mes=calcular_gastado_en_mes(reglas, cotizaciones, referencia),
        gastos_fijos_pagados=comercios_pagados_en_mes(referencia),
        conversiones_en_curso=calcular_conversiones_en_curso(reglas, cotizaciones),
    )
