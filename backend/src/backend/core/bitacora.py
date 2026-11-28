"""Bitácora: el registro de todo lo que pasó con cada operación."""

import sqlite3

from backend.core.db import conexion
from backend.core.modelos import EventoBitacora


def registrar_evento(
    operacion_id: str, tipo: str, mensaje: str, con: sqlite3.Connection | None = None
) -> EventoBitacora:
    """Si se pasa `con`, el evento se guarda en la misma transacción que el cambio que lo causó."""
    evento = EventoBitacora(operacion_id=operacion_id, tipo=tipo, mensaje=mensaje)
    fila = (evento.id, evento.operacion_id, evento.tipo, evento.mensaje, evento.fecha.isoformat())
    consulta = "INSERT INTO bitacora (id, operacion_id, tipo, mensaje, fecha) VALUES (?, ?, ?, ?, ?)"
    if con is not None:
        con.execute(consulta, fila)
    else:
        with conexion() as nueva:
            nueva.execute(consulta, fila)
    return evento


def listar_eventos(limite: int = 50, operacion_id: str | None = None) -> list[EventoBitacora]:
    """Más reciente primero."""
    consulta = "SELECT * FROM bitacora"
    parametros: tuple = ()
    if operacion_id:
        consulta += " WHERE operacion_id = ?"
        parametros = (operacion_id,)
    consulta += " ORDER BY fecha DESC, rowid DESC LIMIT ?"
    with conexion() as con:
        filas = con.execute(consulta, (*parametros, limite)).fetchall()
    return [EventoBitacora(**dict(fila)) for fila in filas]
