"""Agente de pagos.

Propone el pago de cada gasto fijo del mandato que todavía no está comprometido este mes:

- Lee ``obtener_reglas().pagos.gastos_fijos`` y descarta los de ``comercios_pagados_en_mes()``
  (pagados, en curso o esperando aprobación) y los que la persona ya pagó este mes por su cuenta
  en Belo (``core.historial.pagos_fuera_actuales``), con un aviso para cada uno.
- Cada pendiente sale con su monto exacto, desde la cuenta operativa de su moneda
  (``cuenta_operativa``: ``USD → cuenta_usd``, ``ARS → cuenta_ars``, ``COP → cuenta_cop``…)
  hacia ``comercio:<nombre>``. Funciona igual en los 7 países.
- Solo propone los gastos fijos que tienen ``destino`` (a dónde se transfiere en Belo: alias,
  CBU, CVU, belotag o mail). Si falta, avisa y no lo propone: un pago sin destino no se puede
  ejecutar y quedaría aprobado para siempre. El ejecutor toma la dirección del mandato.
- Si el planificador definió un ``orden_pagos``, lo respeta. Los comercios del orden que no
  son gastos fijos del mandato se ignoran (el LLM no puede agregar pagos), y los gastos fijos
  que el orden no menciona van al final, por prioridad (no se pierde ninguno).
- Sin plan, ordena por la ``prioridad`` del gasto (1 primero). Importa porque el motor
  descuenta lo comprometido: si el saldo no alcanza, lo prioritario se decide antes.

Este agente solo PROPONE y no usa LLM. Decide el núcleo (``decidir_operacion``): el límite sin
aprobación, el presupuesto, el saldo y los duplicados los aplica el motor, no este agente.
Corre DESPUÉS de ejecutar la conversión: si no, los pagos en pesos quedan bloqueados por saldo.

Idempotencia: los pagos NO usan clave por intención (un pago bloqueado por saldo debe poder
re-proponerse en otro flujo). Para que reejecutar este nodo dentro del MISMO flujo no duplique
propuestas, el id de cada pago se deriva del ``thread_id`` y del comercio: la clave
``pago_<id>`` es estable dentro del flujo y distinta entre flujos.
"""

from uuid import NAMESPACE_URL, uuid5

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from backend.belo import obtener_belo
from backend.config import zona_horaria
from backend.core.historial import pagos_fuera_actuales
from backend.core.modelos import (
    Agente,
    ClaveReutilizada,
    GastoFijo,
    Operacion,
    Reglas,
    TipoOperacion,
    cuenta_operativa,
)
from backend.core.operaciones import guardar_operacion, obtener_por_clave
from backend.core.reglas import comercios_pagados_en_mes, obtener_reglas

PREFIJO_COMERCIO = "comercio:"
_ESPACIO_IDS = uuid5(NAMESPACE_URL, "banca-agentica/agentes/pagos")


class PropuestaPagos(BaseModel):
    operaciones: list[Operacion]
    avisos: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- cálculo (puro, sin E/S)


def id_pago(thread_id: str, comercio: str) -> str:
    """Id estable del pago de un comercio dentro de un flujo (UUID derivado, no aleatorio)."""
    return str(uuid5(_ESPACIO_IDS, f"{thread_id}\x1f{comercio}"))


def _por_prioridad(gastos: list[GastoFijo]) -> list[GastoFijo]:
    """Prioridad 1 primero; a igual prioridad, el orden del mandato (``sorted`` es estable)."""
    return sorted(gastos, key=lambda g: g.prioridad)


def ordenar_gastos(gastos: list[GastoFijo], orden_pagos: list[str] | None) -> tuple[list[GastoFijo], list[str]]:
    """Ordena los gastos según el plan. Devuelve (gastos ordenados, comercios del plan ignorados).

    El orden importa: el motor descuenta del saldo lo ya comprometido, así que si no alcanza
    para todo, los primeros en decidirse se lo llevan. Sin plan se usa la ``prioridad`` del
    mandato; los gastos que el plan no mencionó van al final, también por prioridad.
    """
    gastos = _por_prioridad(gastos)
    if not orden_pagos:
        return gastos, []
    por_comercio = {g.comercio: g for g in gastos}
    ordenados: list[GastoFijo] = []
    ignorados: list[str] = []
    fijos = set(por_comercio)
    for comercio in orden_pagos:
        gasto = por_comercio.pop(comercio, None)
        if gasto is not None:
            ordenados.append(gasto)
        elif comercio not in fijos and comercio not in ignorados:  # repetir un gasto real no es inventarlo
            ignorados.append(comercio)
    # Los que el plan no mencionó siguen por prioridad (los repetidos ya salieron del dict).
    ordenados.extend(g for g in gastos if g.comercio in por_comercio)
    return ordenados, ignorados


def proponer_pagos(
    reglas: Reglas,
    ya_pagados: set[str],
    thread_id: str,
    orden_pagos: list[str] | None = None,
) -> PropuestaPagos:
    """Calcula las propuestas de pago. Función pura: no lee ni escribe nada."""
    avisos: list[str] = []
    gastos, ignorados = ordenar_gastos(reglas.pagos.gastos_fijos, orden_pagos)
    if ignorados:
        # Se informa la cantidad, no los nombres: vienen de un texto que puede no ser confiable.
        avisos.append(
            f"El orden de pagos del plan incluía {len(ignorados)} comercio(s) que no son gastos fijos; se ignoran.")

    operaciones: list[Operacion] = []
    for gasto in gastos:
        if gasto.comercio in ya_pagados:
            continue
        if gasto.destino is None:
            avisos.append(
                f"No propongo el pago de {gasto.comercio}: falta a dónde pagarlo. "
                "Elegí el destino en tu mandato (alias, CBU, CVU, belotag o mail).")
            continue
        origen = cuenta_operativa(gasto.moneda)
        if origen is None:
            avisos.append(
                f"No propongo el pago de {gasto.comercio}: no hay una cuenta para pagar en {gasto.moneda}.")
            continue
        operaciones.append(
            Operacion(
                id=id_pago(thread_id, gasto.comercio),
                thread_id=thread_id,
                agente=Agente.PAGOS,
                tipo=TipoOperacion.PAGO,
                monto=gasto.monto,
                moneda=gasto.moneda,
                origen=origen,
                destino=f"{PREFIJO_COMERCIO}{gasto.comercio}",
                motivo=(
                    f"Pago tu gasto fijo de {gasto.comercio} de este mes: {gasto.monto} {gasto.moneda}, "
                    f"desde {origen} a {gasto.destino.direccion} ({gasto.destino.tipo}), según tu mandato."
                ),
            )
        )
    return PropuestaPagos(operaciones=operaciones, avisos=avisos)


# ---------------------------------------------------------------- escrituras del nodo (solo propuestas)


def _guardar(operaciones: list[Operacion], avisos: list[str]) -> list[Operacion]:
    """Guarda las propuestas de forma idempotente.

    Si el nodo se reejecuta en el mismo flujo, ``guardar_operacion`` devuelve la propuesta
    existente. Si existe con otros datos (la persona cambió el monto del gasto entre medio),
    se mantiene la original: el motor la evalúa contra el mandato vigente.
    """
    guardadas: list[Operacion] = []
    for op in operaciones:
        try:
            guardadas.append(guardar_operacion(op))
        except ClaveReutilizada:
            existente = obtener_por_clave(op.clave_idempotencia)
            if existente is not None:
                avisos.append(
                    f"Ya había una propuesta de pago a {op.destino} en este flujo; se mantiene la original.")
                guardadas.append(existente)
    return guardadas


# ---------------------------------------------------------------- nodo del grafo


def _leer_orden(estado: dict, avisos: list[str]) -> list[str] | None:
    """``estado["plan"]["orden_pagos"]``. El plan puede llegar como dict o como modelo de
    Pydantic (igual que lo acepta el agente de ingresos).

    Sin plan o sin ``orden_pagos`` (el planificador no corrió o no eligió orden) se usa la
    prioridad del mandato. Si el orden llegó con un formato inválido, también, pero se avisa.
    """
    plan = estado.get("plan")
    if isinstance(plan, BaseModel):
        plan = plan.model_dump()
    if plan is None:
        return None
    if not isinstance(plan, dict):
        avisos.append(
            "El plan del planificador llegó con un formato inválido: pago por la prioridad de tu mandato.")
        return None
    orden = plan.get("orden_pagos")
    if orden is None:
        return None
    if not isinstance(orden, list) or not all(isinstance(c, str) for c in orden):
        avisos.append(
            "El orden de pagos del plan llegó con un formato inválido: pago por la prioridad de tu mandato.")
        return None
    return orden


def nodo_pagos(estado: dict, config: RunnableConfig) -> dict:
    """Nodo de LangGraph. Usa el ``thread_id`` de la configuración y, si existe, ``estado["plan"]["orden_pagos"]``.

    Devuelve solo lo NUEVO (``ids_operaciones`` y ``errores`` se acumulan con ``operator.add``).
    Después, el nodo de decisión llama a ``decidir_operacion(op_id)`` por cada id.
    """
    thread_id = config["configurable"]["thread_id"]
    reglas = obtener_reglas()
    avisos: list[str] = []
    orden = _leer_orden(estado, avisos)
    fuera = pagos_fuera_actuales(reglas, obtener_belo())   # solo lectura
    for pago in fuera:
        avisos.append(f"{pago.comercio} ya lo pagaste por tu cuenta en Belo el "
                      f"{pago.fecha.astimezone(zona_horaria()):%d/%m} ({pago.monto} {pago.moneda}): "
                      "no lo pago otra vez.")
    propuesta = proponer_pagos(
        reglas, comercios_pagados_en_mes() | {p.comercio for p in fuera}, thread_id, orden)
    avisos.extend(propuesta.avisos)
    guardadas = _guardar(propuesta.operaciones, avisos)
    return {
        "ids_operaciones": [op.id for op in guardadas],
        "errores": [f"pagos: {aviso}" for aviso in avisos],
    }