"""Ingresos registrados por el núcleo.

La API registra el ingreso cuando detecta un depósito en Belo (o por el disparador de la demo)
y le pasa su id al grafo. Así, impuestos y ahorro se validan contra el monto y la moneda reales,
y cada ingreso se reparte una sola vez.
"""

import sqlite3
from datetime import datetime
from decimal import Decimal

from backend.core.db import conexion
from backend.core.modelos import Ingreso, Moneda

# Belo no dice quién envía un depósito: así queda el cliente hasta que la persona lo concilia.
SIN_NOMBRE = "Depósito en Belo"


def registrar_ingreso(monto: Decimal | str, moneda: Moneda | str, cliente: str, descripcion: str = "",
                      referencia_externa: str | None = None) -> Ingreso:
    """Lo llama SOLO la API. Un agente nunca registra ingresos (lo verifica test_arquitectura).

    Con ``referencia_externa`` (el id de la transacción en Belo) es idempotente: si ese depósito ya
    se registró, devuelve el ingreso existente. El índice único de la base decide en un solo paso.
    """
    ingreso = Ingreso(monto=monto, moneda=moneda, cliente=cliente, descripcion=descripcion,
                      referencia_externa=referencia_externa)
    try:
        with conexion() as con:
            con.execute(
                "INSERT INTO ingresos (id, monto, moneda, cliente, descripcion, creado_en, referencia_externa) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ingreso.id, str(ingreso.monto), ingreso.moneda.value, ingreso.cliente,
                 ingreso.descripcion, ingreso.creado_en.isoformat(), referencia_externa),
            )
    except sqlite3.IntegrityError:
        existente = obtener_ingreso_por_referencia(referencia_externa) if referencia_externa else None
        if existente is None:
            raise
        return existente
    return ingreso


def obtener_ingreso(ingreso_id: str) -> Ingreso | None:
    with conexion() as con:
        fila = con.execute("SELECT * FROM ingresos WHERE id = ?", (ingreso_id,)).fetchone()
    return Ingreso(**dict(fila)) if fila else None


def listar_ingresos(limite: int = 50) -> list[Ingreso]:
    """Más recientes primero."""
    with conexion() as con:
        filas = con.execute("SELECT * FROM ingresos ORDER BY creado_en DESC LIMIT ?", (limite,)).fetchall()
    return [Ingreso(**dict(f)) for f in filas]


def obtener_ingreso_por_referencia(referencia_externa: str) -> Ingreso | None:
    with conexion() as con:
        fila = con.execute("SELECT * FROM ingresos WHERE referencia_externa = ?", (referencia_externa,)).fetchone()
    return Ingreso(**dict(fila)) if fila else None


def ultimo_ingreso_externo() -> datetime | None:
    """Cuándo se registró el último depósito de Belo: desde ahí se buscan los nuevos."""
    with conexion() as con:
        fila = con.execute("SELECT MAX(creado_en) AS ultimo FROM ingresos WHERE referencia_externa IS NOT NULL").fetchone()
    return datetime.fromisoformat(fila["ultimo"]) if fila and fila["ultimo"] else None
