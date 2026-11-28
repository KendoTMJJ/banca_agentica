"""Guardar y leer operaciones. SQLite es la fuente de verdad (no el estado del grafo)."""

import json
import sqlite3

from backend.core.bitacora import registrar_evento
from backend.core.db import conexion, transaccion
from backend.core.modelos import (
    EstadoOperacion,
    Operacion,
    OperacionInvalida,
    OperacionNoEncontrada,
)

COLUMNAS = (
    "id", "clave_idempotencia", "thread_id", "agente", "tipo", "monto", "moneda",
    "moneda_destino", "origen", "destino", "motivo", "estado", "decision",
    "regla_aplicada", "explicacion", "resultado_json", "creado_en", "decidido_en",
    "ejecutado_en",
)


def _a_fila(op: Operacion) -> tuple:
    datos = op.model_dump(mode="json")
    datos["resultado_json"] = json.dumps(datos.pop("resultado")) if op.resultado is not None else None
    return tuple(datos[columna] for columna in COLUMNAS)


def fila_a_operacion(fila: sqlite3.Row) -> Operacion:
    datos = dict(fila)
    resultado = datos.pop("resultado_json")
    datos["resultado"] = json.loads(resultado) if resultado else None
    return Operacion(**datos)


def guardar_operacion(op: Operacion) -> Operacion:
    """Guarda una propuesta nueva. Solo entran propuestas limpias: el resto lo decide el núcleo.

    Falla si el id o la clave ya existen (nunca se duplican).
    """
    ya_decidida = (
        op.estado != EstadoOperacion.PROPUESTA
        or op.decision is not None
        or op.regla_aplicada is not None
        or op.resultado is not None
        or op.decidido_en is not None
        or op.ejecutado_en is not None
    )
    if ya_decidida:
        raise OperacionInvalida(
            "Solo se guardan propuestas sin decidir: el estado lo cambia el motor de reglas"
        )

    marcadores = ", ".join("?" for _ in COLUMNAS)
    with transaccion() as con:
        con.execute(
            # Seguro: COLUMNAS es una constante del código; los valores van con '?'.
            f"INSERT INTO operaciones ({', '.join(COLUMNAS)}) VALUES ({marcadores})",  # noqa: S608
            _a_fila(op),
        )
        registrar_evento(
            op.id, "propuesta_creada",
            f"{op.agente.value} propone {op.tipo.value} de {op.monto} {op.moneda.value}: {op.motivo}",
            con=con,
        )
    return op


def obtener_operacion(op_id: str) -> Operacion:
    with conexion() as con:
        fila = con.execute("SELECT * FROM operaciones WHERE id = ?", (op_id,)).fetchone()
    if fila is None:
        raise OperacionNoEncontrada(op_id)
    return fila_a_operacion(fila)


def listar_operaciones(
    estado: EstadoOperacion | str | None = None,
    thread_id: str | None = None,
    limite: int = 100,
) -> list[Operacion]:
    """Más reciente primero."""
    condiciones, parametros = [], []
    if estado:
        condiciones.append("estado = ?")
        parametros.append(str(estado))
    if thread_id:
        condiciones.append("thread_id = ?")
        parametros.append(thread_id)
    consulta = "SELECT * FROM operaciones"
    if condiciones:
        consulta += " WHERE " + " AND ".join(condiciones)
    consulta += " ORDER BY creado_en DESC, rowid DESC LIMIT ?"
    with conexion() as con:
        filas = con.execute(consulta, (*parametros, limite)).fetchall()
    return [fila_a_operacion(f) for f in filas]


def guardar_explicacion(op_id: str, explicacion: str) -> Operacion:
    """La explicación se agrega al final; no cambia el estado."""
    with transaccion() as con:
        cursor = con.execute(
            "UPDATE operaciones SET explicacion = ? WHERE id = ?", (explicacion, op_id)
        )
        if cursor.rowcount == 0:
            raise OperacionNoEncontrada(op_id)
        registrar_evento(op_id, "explicacion", explicacion, con=con)
    return obtener_operacion(op_id)
