"""Motor de reglas (CONTRATOS §5).

Código determinista: sin LLM, sin red, sin aleatoriedad. Mismas entradas, misma salida.
Los textos externos (motivo, descripciones de cobros) NUNCA se leen aquí: solo
tipo, montos, monedas, cuentas y destinos.
"""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from backend.core.db import conexion
from backend.core.modelos import (
    Decision,
    EstadoOperacion,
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
CUENTA_IMPUESTOS = "reserva_impuestos"

# USDC es un dólar digital: para comparar límites se toma 1 USDC = 1 USD.
EQUIVALENTES = {Moneda.USDC: Moneda.USD}


class ContextoEvaluacion(BaseModel):
    """Datos que el motor no puede saber solo. Los calcula el código del agente, nunca el LLM."""

    cotizaciones: dict[str, Decimal] = Field(default_factory=dict)  # ej. {"USD-ARS": Decimal("1150")}
    monto_base_ingreso: Decimal | None = None  # ingreso del que salen impuestos y ahorro
    gastado_en_mes: Decimal = Decimal(0)  # pagos ejecutados del mes, en la moneda del presupuesto
    monto_conversion_autorizado: Decimal | None = None  # lo necesario para los gastos fijos del mes


def _decision(tipo: TipoDecision, regla: str, detalle: str) -> Decision:
    return Decision(decision=tipo, regla_aplicada=regla, detalle=detalle)


def _bloquear(regla: str, detalle: str) -> Decision:
    return _decision(TipoDecision.BLOQUEADA, regla, detalle)


def _preguntar(regla: str, detalle: str) -> Decision:
    return _decision(TipoDecision.REQUIERE_APROBACION, regla, detalle)


def _auto(regla: str, detalle: str) -> Decision:
    return _decision(TipoDecision.AUTO, regla, detalle)


def convertir(monto: Decimal, de: Moneda, a: Moneda, cotizaciones: dict[str, Decimal]) -> Decimal | None:
    """Convierte con la cotización disponible. None si no hay cotización (el motor entonces pregunta)."""
    de, a = EQUIVALENTES.get(de, de), EQUIVALENTES.get(a, a)
    if de == a:
        return monto
    if f"{de}-{a}" in cotizaciones:
        return monto * Decimal(cotizaciones[f"{de}-{a}"])
    if f"{a}-{de}" in cotizaciones:
        return monto / Decimal(cotizaciones[f"{a}-{de}"])
    return None


def _comercio(destino: str) -> str:
    return destino.removeprefix(PREFIJO_COMERCIO)


def evaluar(
    operacion: Operacion,
    reglas: Reglas,
    saldos: list[Saldo],
    contexto: ContextoEvaluacion | None = None,
) -> Decision:
    """Primera regla que aplica, gana. Ante la duda: requiere_aprobacion, nunca auto."""
    contexto = contexto or ContextoEvaluacion()
    tipo = operacion.tipo

    # 1. Pago a un comercio fuera de la lista permitida.
    if tipo == TipoOperacion.PAGO and _comercio(operacion.destino) not in reglas.pagos.comercios_permitidos:
        return _bloquear(
            "pagos.comercio_no_permitido",
            f"'{_comercio(operacion.destino)}' no está en tus comercios permitidos",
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
        # 3. Supera el límite sin aprobación.
        limite = reglas.pagos.limite_sin_aprobacion
        monto_en_limite = convertir(operacion.monto, operacion.moneda, limite.moneda, contexto.cotizaciones)
        if monto_en_limite is None:
            return _preguntar("pagos.sin_cotizacion", f"No hay cotización {operacion.moneda}-{limite.moneda}")
        if monto_en_limite > limite.monto:
            return _preguntar(
                "pagos.limite_sin_aprobacion",
                f"{operacion.monto} {operacion.moneda} supera tu límite de {limite.monto} {limite.moneda}",
            )

        # 4. Haría superar el presupuesto mensual.
        presupuesto = reglas.pagos.presupuesto_mensual
        monto_en_presupuesto = convertir(
            operacion.monto, operacion.moneda, presupuesto.moneda, contexto.cotizaciones
        )
        if monto_en_presupuesto is None:
            return _preguntar(
                "pagos.sin_cotizacion", f"No hay cotización {operacion.moneda}-{presupuesto.moneda}"
            )
        if contexto.gastado_en_mes + monto_en_presupuesto > presupuesto.monto:
            return _preguntar(
                "pagos.presupuesto_mensual",
                f"Superaría tu presupuesto mensual de {presupuesto.monto} {presupuesto.moneda}",
            )
        return _auto("pagos.dentro_de_limites", "Comercio permitido, dentro del límite y del presupuesto")

    # 5. Impuestos y ahorro: solo auto con el porcentaje exacto de la regla y al destino correcto.
    if tipo in (TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO):
        if tipo == TipoOperacion.SEPARAR_IMPUESTOS:
            porcentaje, destino, nombre = reglas.ingresos.porcentaje_impuestos, CUENTA_IMPUESTOS, "impuestos"
        else:
            porcentaje, destino, nombre = reglas.ingresos.porcentaje_ahorro, reglas.ingresos.destino_ahorro, "ahorro"
        regla = f"ingresos.porcentaje_{nombre}"
        if operacion.destino != destino:
            return _preguntar(regla, f"El destino debería ser '{destino}'")
        if contexto.monto_base_ingreso is None:
            return _preguntar(regla, "No se indicó el ingreso del que sale este monto")
        esperado = normalizar_monto(contexto.monto_base_ingreso * porcentaje / Decimal(100))
        if operacion.monto != esperado:
            return _preguntar(regla, f"Se esperaba {esperado} ({porcentaje}% del ingreso)")
        return _auto(regla, f"{porcentaje}% del ingreso, según tu regla")

    # 6. Conversión: auto solo hasta lo necesario para los gastos fijos.
    if tipo == TipoOperacion.CONVERSION:
        local = reglas.moneda_local
        cuenta_destino = next((s for s in saldos if s.cuenta == operacion.destino), None)
        if operacion.moneda_destino != local or operacion.moneda == local:
            return _preguntar("conversion.moneda", f"Solo se convierte automáticamente hacia {local}")
        if cuenta_destino is None or cuenta_destino.moneda != local:
            return _preguntar("conversion.destino", f"El destino debe ser una cuenta propia en {local}")
        tope = contexto.monto_conversion_autorizado
        if tope is not None and operacion.monto <= tope:
            return _auto("conversion.gastos_fijos", "Solo lo necesario para tus gastos fijos del mes")
        return _preguntar("conversion.fuera_de_gastos_fijos", "La conversión no es para gastos fijos")

    # 7. Congelar tarjeta: acción de protección.
    if tipo == TipoOperacion.CONGELAR_TARJETA:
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
    with conexion() as con:
        con.execute(
            "INSERT INTO reglas (id, datos_json) VALUES (1, ?) "
            "ON CONFLICT (id) DO UPDATE SET datos_json = excluded.datos_json",
            (reglas.model_dump_json(),),
        )
    return reglas


def calcular_gastado_en_mes(
    reglas: Reglas, cotizaciones: dict[str, Decimal], referencia: datetime | None = None
) -> Decimal:
    """Suma de pagos ejecutados en el mes de `referencia`, en la moneda del presupuesto.

    Lanza ValueError si falta una cotización: mejor no evaluar que subestimar el gasto.
    """
    referencia = referencia or ahora()
    moneda_presupuesto = reglas.pagos.presupuesto_mensual.moneda
    total = Decimal(0)
    for op in listar_operaciones(estado=EstadoOperacion.EJECUTADA, limite=10_000):
        if op.tipo != TipoOperacion.PAGO or op.ejecutado_en is None:
            continue
        if (op.ejecutado_en.year, op.ejecutado_en.month) != (referencia.year, referencia.month):
            continue
        convertido = convertir(op.monto, op.moneda, moneda_presupuesto, cotizaciones)
        if convertido is None:
            raise ValueError(f"Falta la cotización {op.moneda}-{moneda_presupuesto}")
        total += convertido
    return total
