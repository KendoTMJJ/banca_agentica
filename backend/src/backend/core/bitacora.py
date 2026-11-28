"""Bitácora: el registro de todo lo que pasó con cada operación."""

from backend.core.db import conexion
from backend.core.modelos import EventoBitacora


def registrar_evento(operacion_id: str, tipo: str, mensaje: str) -> EventoBitacora:
    evento = EventoBitacora(operacion_id=operacion_id, tipo=tipo, mensaje=mensaje)
    with conexion() as con:
        con.execute(
            "INSERT INTO bitacora (id, operacion_id, tipo, mensaje, fecha) VALUES (?, ?, ?, ?, ?)",
            (evento.id, evento.operacion_id, evento.tipo, evento.mensaje, evento.fecha.isoformat()),
        )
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
