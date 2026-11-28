"""Análisis guardados: lo que los agentes producen para mostrarle a la persona.

Facturas leídas, simulaciones del mandato, respuestas del explicador. Se guardan tal cual (JSON)
para que la pantalla los vuelva a mostrar después de recargar. No son decisiones: las decisiones
viven en ``operaciones`` y su historia en la ``bitacora``.
"""

import json
from uuid import uuid4

from backend.core.db import conexion, transaccion
from backend.core.modelos import ahora


def guardar_analisis(tipo: str, datos: dict) -> tuple[str, str]:
    """Guarda y devuelve (id, fecha ISO)."""
    id_, fecha = str(uuid4()), ahora().isoformat()
    with transaccion() as con:
        con.execute("INSERT INTO analisis (id, tipo, datos_json, fecha) VALUES (?, ?, ?, ?)",
                    (id_, tipo, json.dumps(datos, ensure_ascii=False), fecha))
    return id_, fecha


def listar_analisis(tipo: str, limite: int = 50) -> list[dict]:
    """Más recientes primero. Cada uno con ``id`` y ``fecha`` además de sus datos."""
    with conexion() as con:
        filas = con.execute("SELECT id, datos_json, fecha FROM analisis WHERE tipo = ? ORDER BY fecha DESC LIMIT ?",
                            (tipo, limite)).fetchall()
    return [{**json.loads(f["datos_json"]), "id": f["id"], "fecha": f["fecha"]} for f in filas]


def obtener_analisis(tipo: str, id_: str) -> dict | None:
    with conexion() as con:
        fila = con.execute("SELECT id, datos_json, fecha FROM analisis WHERE tipo = ? AND id = ?",
                           (tipo, id_)).fetchone()
    return {**json.loads(fila["datos_json"]), "id": fila["id"], "fecha": fila["fecha"]} if fila else None
