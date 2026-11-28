"""Conciliación de cobros: de qué cliente es cada depósito de Belo.

Belo no informa quién envía un depósito (ni nombre ni cuenta). El agente conciliador sugiere el
cliente comparando el monto y la fecha con los cobros que se esperaban; la persona confirma o
elige otro. Lo confirmado pasa a ser el nombre del ingreso y alimenta el historial por cliente.
"""

from typing import Literal, NamedTuple

from backend.core.db import conexion, transaccion
from backend.core.ingresos import SIN_NOMBRE
from backend.core.modelos import ahora

Estado = Literal["sugerida", "confirmada"]


class Conciliacion(NamedTuple):
    ingreso_id: str
    cliente: str | None
    estado: Estado
    confianza: str | None
    motivo: str


def guardar_sugerencia(ingreso_id: str, cliente: str | None, confianza: str, motivo: str) -> None:
    """Guarda la sugerencia del agente. Nunca pisa una conciliación ya confirmada por la persona."""
    with transaccion() as con:
        con.execute(
            "INSERT INTO conciliaciones (ingreso_id, cliente, estado, confianza, motivo, fecha) "
            "VALUES (?, ?, 'sugerida', ?, ?, ?) "
            "ON CONFLICT(ingreso_id) DO UPDATE SET cliente = excluded.cliente, confianza = excluded.confianza, "
            "motivo = excluded.motivo, fecha = excluded.fecha WHERE conciliaciones.estado = 'sugerida'",
            (ingreso_id, cliente, confianza, motivo, ahora().isoformat()),
        )


def confirmar(ingreso_id: str, cliente: str) -> None:
    """La persona dice de quién es el cobro. Queda como nombre del ingreso."""
    with transaccion() as con:
        con.execute(
            "INSERT INTO conciliaciones (ingreso_id, cliente, estado, confianza, motivo, fecha) "
            "VALUES (?, ?, 'confirmada', NULL, 'confirmado por la persona', ?) "
            "ON CONFLICT(ingreso_id) DO UPDATE SET cliente = excluded.cliente, estado = 'confirmada', "
            "motivo = excluded.motivo, fecha = excluded.fecha",
            (ingreso_id, cliente, ahora().isoformat()),
        )
        con.execute("UPDATE ingresos SET cliente = ? WHERE id = ?", (cliente, ingreso_id))


def obtener(ingreso_id: str) -> Conciliacion | None:
    with conexion() as con:
        fila = con.execute("SELECT ingreso_id, cliente, estado, confianza, motivo FROM conciliaciones "
                           "WHERE ingreso_id = ?", (ingreso_id,)).fetchone()
    return Conciliacion(**dict(fila)) if fila else None


def pendientes(limite: int = 50) -> list[str]:
    """Ids de los cobros de Belo sin nombre que la persona todavía no concilió (más nuevos primero)."""
    with conexion() as con:
        filas = con.execute(
            "SELECT i.id FROM ingresos i LEFT JOIN conciliaciones c ON c.ingreso_id = i.id "
            "WHERE i.cliente = ? AND i.referencia_externa IS NOT NULL "
            "AND (c.estado IS NULL OR c.estado = 'sugerida') ORDER BY i.creado_en DESC LIMIT ?",
            (SIN_NOMBRE, limite)).fetchall()
    return [f["id"] for f in filas]


def clientes_por_movimiento() -> dict[str, str]:
    """{id del depósito en Belo: cliente} de lo que la persona confirmó (para el historial)."""
    with conexion() as con:
        filas = con.execute(
            "SELECT i.referencia_externa AS ref, c.cliente FROM conciliaciones c JOIN ingresos i ON i.id = c.ingreso_id "
            "WHERE c.estado = 'confirmada' AND i.referencia_externa IS NOT NULL AND c.cliente IS NOT NULL").fetchall()
    return {f["ref"]: f["cliente"] for f in filas}


def cliente_del_ingreso(ingreso_id: str) -> str | None:
    """El cliente confirmado o, si no, el sugerido (para que el planificador tenga contexto)."""
    conciliacion = obtener(ingreso_id)
    return conciliacion.cliente if conciliacion else None
