"""Máquina de estados de la operación (CONTRATOS §3).

Toda transición es atómica y condicional:
    UPDATE operaciones SET estado = :hacia WHERE id = :id AND estado = :desde
Si no se actualiza ninguna fila, alguien más la cambió antes: TransicionInvalida (HTTP 409).
Así se evitan la doble aprobación y las carreras entre hilos.
"""

import json
from datetime import datetime

from backend.core.bitacora import registrar_evento
from backend.core.db import conexion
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


def transicionar(
    op_id: str,
    desde: EstadoOperacion | str,
    hacia: EstadoOperacion | str,
    **campos,
) -> Operacion:
    """Cambia el estado solo si la operación sigue en `desde`. Devuelve la operación actualizada."""
    desde, hacia = EstadoOperacion(desde), EstadoOperacion(hacia)
    if not transicion_valida(desde, hacia):
        raise TransicionInvalida(f"No se permite {desde} -> {hacia}")

    desconocidos = set(campos) - CAMPOS_ACTUALIZABLES
    if desconocidos:
        raise ValueError(f"Campos no actualizables: {sorted(desconocidos)}")

    if desde in (EstadoOperacion.PROPUESTA, EstadoOperacion.REQUIERE_APROBACION):
        campos.setdefault("decidido_en", ahora())
    if hacia == EstadoOperacion.EJECUTADA:
        campos.setdefault("ejecutado_en", ahora())

    columnas = [_a_columna(nombre, valor) for nombre, valor in campos.items()]
    asignaciones = ", ".join(["estado = ?"] + [f"{col} = ?" for col, _ in columnas])
    valores = [hacia.value] + [valor for _, valor in columnas]

    with conexion() as con:
        cursor = con.execute(
            f"UPDATE operaciones SET {asignaciones} WHERE id = ? AND estado = ?",
            (*valores, op_id, desde.value),
        )
        if cursor.rowcount == 0:
            fila = con.execute("SELECT estado FROM operaciones WHERE id = ?", (op_id,)).fetchone()
            if fila is None:
                raise OperacionNoEncontrada(op_id)
            raise TransicionInvalida(
                f"La operación está en '{fila['estado']}', no en '{desde.value}'"
            )

    registrar_evento(op_id, "transicion", f"{desde.value} -> {hacia.value}")
    return obtener_operacion(op_id)


def aplicar_decision(op_id: str, decision: Decision) -> Operacion:
    """Lleva una propuesta al estado que decidió el motor de reglas."""
    operacion = transicionar(
        op_id,
        EstadoOperacion.PROPUESTA,
        ESTADO_POR_DECISION[decision.decision],
        decision=decision.decision,
        regla_aplicada=decision.regla_aplicada,
    )
    registrar_evento(
        op_id, "decision", f"{decision.decision.value} por {decision.regla_aplicada}: {decision.detalle}"
    )
    return operacion
