"""Ingresos registrados por el núcleo.

La API registra el ingreso cuando llega el evento (POST /demo/ingreso) y le pasa
su id al grafo. Así, impuestos y ahorro se validan contra el monto y la moneda
reales, y cada ingreso se reparte una sola vez.
"""

from decimal import Decimal

from backend.core.db import conexion
from backend.core.modelos import Ingreso, Moneda


def registrar_ingreso(monto: Decimal | str, moneda: Moneda | str, cliente: str, descripcion: str = "") -> Ingreso:
    """Lo llama SOLO la API al recibir el evento. Un agente nunca registra ingresos
    (lo verifica tests/test_arquitectura.py). Pendiente: contrastarlo con los movimientos
    de Belo cuando el cliente tenga obtener_movimientos().
    """
    ingreso = Ingreso(monto=monto, moneda=moneda, cliente=cliente, descripcion=descripcion)
    with conexion() as con:
        con.execute(
            "INSERT INTO ingresos (id, monto, moneda, cliente, descripcion, creado_en) VALUES (?, ?, ?, ?, ?, ?)",
            (ingreso.id, str(ingreso.monto), ingreso.moneda.value, ingreso.cliente,
             ingreso.descripcion, ingreso.creado_en.isoformat()),
        )
    return ingreso


def obtener_ingreso(ingreso_id: str) -> Ingreso | None:
    with conexion() as con:
        fila = con.execute("SELECT * FROM ingresos WHERE id = ?", (ingreso_id,)).fetchone()
    return Ingreso(**dict(fila)) if fila else None
