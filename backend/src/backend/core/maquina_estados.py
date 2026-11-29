"""Máquina de estados de la operación (CONTRATOS §3).

Toda transición es atómica y condicional:
    UPDATE operaciones SET estado = :hacia WHERE id = :id AND estado = :desde
Si no se actualiza ninguna fila, alguien más la cambió antes: TransicionInvalida (HTTP 409).
Así se evitan la doble aprobación y las carreras entre hilos.

Transiciones críticas protegidas con llaves (ver _llaves.py):
- salir de 'propuesta' exige LLAVE_MOTOR (solo decision.decidir_operacion la tiene);
- salir de 'requiere_aprobacion' exige LLAVE_PERSONA (solo aprobar/rechazar_operacion).
El cambio de estado y su evento de bitácora se guardan juntos.
"""

import json
from datetime import datetime

from backend.core._llaves import LLAVE_MOTOR, LLAVE_PERSONA, Llave
from backend.core.bitacora import registrar_evento
from backend.core.db import transaccion
from backend.core.modelos import (
    Decision,
    EstadoOperacion,
    Operacion,
    OperacionNoEncontrada,
    TipoDecision,
    TransicionInvalida,
    ahora,
    transicion_valida,
)
from backend.core.operaciones import obtener_operacion

CAMPOS_ACTUALIZABLES = {
    "decision", "regla_aplicada", "explicacion", "resultado", "decidido_en", "ejecutado_en",
}

ESTADO_POR_DECISION = {
    TipoDecision.AUTO: EstadoOperacion.APROBADA,
    TipoDecision.REQUIERE_APROBACION: EstadoOperacion.REQUIERE_APROBACION,
    TipoDecision.BLOQUEADA: EstadoOperacion.BLOQUEADA,
}


def _a_columna(nombre: str, valor) -> tuple[str, object]:
    if nombre == "resultado":
        return "resultado_json", json.dumps(valor) if valor is not None else None
    if isinstance(valor, datetime):
        return nombre, valor.isoformat()
    if hasattr(valor, "value"):  # enumeraciones
        return nombre, valor.value
    return nombre, valor


def _exigir_decision(hacia: EstadoOperacion, campos: dict) -> None:
    """Salir de 'propuesta' sin una decisión coherente del motor es saltarse las reglas."""
    decision, regla = campos.get("decision"), campos.get("regla_aplicada")
    if decision is None or not regla:
        raise TransicionInvalida(
            "Una propuesta solo sale con una decisión del motor de reglas (usar aplicar_decision)"
        )
    if ESTADO_POR_DECISION[TipoDecision(decision)] != hacia:
        raise TransicionInvalida(f"La decisión '{decision}' no lleva al estado '{hacia.value}'")


LLAVE_REQUERIDA = {
    EstadoOperacion.PROPUESTA: LLAVE_MOTOR,  # solo el motor decide
    EstadoOperacion.REQUIERE_APROBACION: LLAVE_PERSONA,  # solo la persona aprueba o rechaza
}


def transicionar(
    op_id: str,
    desde: EstadoOperacion | str,
    hacia: EstadoOperacion | str,
    mensaje: str | None = None,
    *,
    llave: Llave | None = None,
    **campos,
) -> Operacion:
    """Cambia el estado solo si la operación sigue en `desde`. Devuelve la operación actualizada.

    Salir de 'propuesta' o de 'requiere_aprobacion' exige la llave correspondiente.
    """
    desde, hacia = EstadoOperacion(desde), EstadoOperacion(hacia)
    if not transicion_valida(desde, hacia):
        raise TransicionInvalida(f"No se permite {desde} -> {hacia}")

    requerida = LLAVE_REQUERIDA.get(desde)
    if requerida is not None and llave is not requerida:
        quien = "el motor de reglas (decidir_operacion)" if requerida is LLAVE_MOTOR else \
            "la persona (aprobar_operacion / rechazar_operacion)"
        raise TransicionInvalida(f"Salir de '{desde.value}' solo lo puede hacer {quien}")

    desconocidos = set(campos) - CAMPOS_ACTUALIZABLES
    if desconocidos:
        raise ValueError(f"Campos no actualizables: {sorted(desconocidos)}")

    if desde == EstadoOperacion.PROPUESTA:
        _exigir_decision(hacia, campos)
    if desde in (EstadoOperacion.PROPUESTA, EstadoOperacion.REQUIERE_APROBACION):
        campos.setdefault("decidido_en", ahora())
    if hacia == EstadoOperacion.EJECUTADA:
        campos.setdefault("ejecutado_en", ahora())

    columnas = [_a_columna(nombre, valor) for nombre, valor in campos.items()]
    asignaciones = ", ".join(["estado = ?"] + [f"{col} = ?" for col, _ in columnas])
    valores = [hacia.value] + [valor for _, valor in columnas]
    texto_evento = f"{desde.value} -> {hacia.value}" + (f": {mensaje}" if mensaje else "")

    with transaccion() as con:
        cursor = con.execute(
            # Seguro: columnas validadas contra CAMPOS_ACTUALIZABLES; los valores van con '?'.
            f"UPDATE operaciones SET {asignaciones} WHERE id = ? AND estado = ?",  # noqa: S608
            (*valores, op_id, desde.value),
        )
        if cursor.rowcount == 0:
            fila = con.execute("SELECT estado FROM operaciones WHERE id = ?", (op_id,)).fetchone()
            if fila is None:
                raise OperacionNoEncontrada(op_id)
            raise TransicionInvalida(
                f"La operación está en '{fila['estado']}', no en '{desde.value}'"
            )
        registrar_evento(op_id, "transicion", texto_evento, con=con)

    return obtener_operacion(op_id)


def aplicar_decision(op_id: str, decision: Decision, *, llave: Llave | None = None) -> Operacion:
    """Lleva una propuesta al estado que decidió el motor. Exige LLAVE_MOTOR:
    una Decision fabricada fuera de decidir_operacion() no puede aplicarse.
    """
    return transicionar(
        op_id,
        EstadoOperacion.PROPUESTA,
        ESTADO_POR_DECISION[decision.decision],
        mensaje=f"{decision.decision.value} por {decision.regla_aplicada} ({decision.detalle})",
        llave=llave,
        decision=decision.decision,
        regla_aplicada=decision.regla_aplicada,
    )
