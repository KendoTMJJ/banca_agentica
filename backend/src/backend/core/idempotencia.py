"""Idempotencia de ejecución (CONTRATOS §6).

Garantiza que una operación lógica se ejecute en Belo como máximo una vez,
aunque haya reintentos, reanudaciones de LangGraph, hilos simultáneos o reinicios.
Un checkpoint de LangGraph NO reemplaza este control.
"""

import hashlib
import json
import sqlite3
from uuid import uuid4

from backend.core.db import conexion
from backend.core.modelos import ClaveReutilizada, EstadoEjecucion, Operacion, Reserva


def calcular_hash_payload(op: Operacion) -> str:
    canonico = json.dumps(op.payload(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonico.encode()).hexdigest()


def _fila_a_reserva(fila: sqlite3.Row) -> Reserva:
    datos = dict(fila)
    resultado = datos.pop("resultado_json")
    return Reserva(
        operacion_id=datos["operacion_id"],
        clave_idempotencia=datos["clave_idempotencia"],
        hash_payload=datos["hash_payload"],
        estado=datos["estado"],
        referencia_externa=datos["referencia_externa"],
        resultado=json.loads(resultado) if resultado else None,
    )


class GestorIdempotencia:
    def reservar(self, operacion_id: str, clave: str, hash_payload: str) -> Reserva:
        """Crea la reserva en 'pendiente'. Si la clave ya existe, devuelve la existente.

        Lanza ClaveReutilizada si la clave (o la operación) ya existe con otro payload.
        """
        try:
            with conexion() as con:
                con.execute(
                    "INSERT INTO ejecuciones_operacion "
                    "(id, operacion_id, clave_idempotencia, hash_payload, estado) "
                    "VALUES (?, ?, ?, ?, 'pendiente')",
                    (str(uuid4()), operacion_id, clave, hash_payload),
                )
        except sqlite3.IntegrityError:
            existente = self.obtener_estado(clave)
            if existente is None or existente.operacion_id != operacion_id:
                raise ClaveReutilizada(f"La clave u operación ya se usó con otros datos: {clave}") from None
            if existente.hash_payload != hash_payload:
                raise ClaveReutilizada(f"La clave {clave} ya se usó con otro payload") from None
            return existente
        return self.obtener_estado(clave)

    def reservar_operacion(self, op: Operacion) -> Reserva:
        return self.reservar(op.id, op.clave_idempotencia, calcular_hash_payload(op))

    def _cambiar_estado(self, clave: str, hacia: EstadoEjecucion, desde: tuple[EstadoEjecucion, ...],
                        **columnas) -> bool:
        asignaciones = ", ".join(
            ["estado = ?", "actualizado_en = CURRENT_TIMESTAMP"] + [f"{c} = ?" for c in columnas]
        )
        marcadores = ", ".join("?" for _ in desde)
        with conexion() as con:
            cursor = con.execute(
                f"UPDATE ejecuciones_operacion SET {asignaciones} "
                f"WHERE clave_idempotencia = ? AND estado IN ({marcadores})",
                (hacia.value, *columnas.values(), clave, *(d.value for d in desde)),
            )
        return cursor.rowcount == 1

    def marcar_procesando(self, clave: str) -> bool:
        """Solo un proceso gana: devuelve False si otro ya la tomó."""
        return self._cambiar_estado(clave, EstadoEjecucion.PROCESANDO, (EstadoEjecucion.PENDIENTE,))

    def marcar_completada(self, clave: str, referencia_externa: str | None, resultado: dict) -> bool:
        return self._cambiar_estado(
            clave, EstadoEjecucion.COMPLETADA,
            (EstadoEjecucion.PROCESANDO, EstadoEjecucion.DESCONOCIDA),
            referencia_externa=referencia_externa,
            resultado_json=json.dumps(resultado),
        )

    def marcar_fallida(self, clave: str, motivo: str) -> bool:
        return self._cambiar_estado(
            clave, EstadoEjecucion.FALLIDA,
            (EstadoEjecucion.PROCESANDO, EstadoEjecucion.DESCONOCIDA),
            resultado_json=json.dumps({"error": motivo}),
        )

    def marcar_desconocida(self, clave: str) -> bool:
        """Timeout o caída: NO es un fallo. Nunca se reintenta a ciegas."""
        return self._cambiar_estado(clave, EstadoEjecucion.DESCONOCIDA, (EstadoEjecucion.PROCESANDO,))

    def obtener_estado(self, clave: str) -> Reserva | None:
        with conexion() as con:
            fila = con.execute(
                "SELECT * FROM ejecuciones_operacion WHERE clave_idempotencia = ?", (clave,)
            ).fetchone()
        return _fila_a_reserva(fila) if fila else None

    def listar_desconocidas(self) -> list[Reserva]:
        with conexion() as con:
            filas = con.execute(
                "SELECT * FROM ejecuciones_operacion WHERE estado = 'desconocida'"
            ).fetchall()
        return [_fila_a_reserva(f) for f in filas]


gestor_idempotencia = GestorIdempotencia()
