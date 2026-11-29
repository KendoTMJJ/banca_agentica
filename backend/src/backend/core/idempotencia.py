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
from backend.core.modelos import (
    ClaveReutilizada,
    EstadoEjecucion,
    EstadoOperacion,
    Operacion,
    OperacionInvalida,
    Reserva,
)
from backend.core.operaciones import obtener_operacion

# Solo se puede reservar una operación que el motor (o la persona) ya aprobó.
ESTADOS_RESERVABLES = {EstadoOperacion.APROBADA, EstadoOperacion.EJECUTANDO}

# Únicas columnas que _cambiar_estado puede escribir además del estado.
# Sus nombres se insertan en el SQL, así que nunca pueden venir de fuera.
COLUMNAS_ACTUALIZABLES = {"referencia_externa", "resultado_json"}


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
        """Reserva leyendo el estado REAL desde la base (no el del objeto que llega)."""
        estado_real = obtener_operacion(op.id).estado
        if estado_real not in ESTADOS_RESERVABLES:
            raise OperacionInvalida(f"No se puede ejecutar una operación en estado '{estado_real.value}'")
        return self.reservar(op.id, op.clave_idempotencia, calcular_hash_payload(op))

    def _cambiar_estado(self, clave: str, hacia: EstadoEjecucion, desde: tuple[EstadoEjecucion, ...],
                        **columnas) -> bool:
        no_permitidas = set(columnas) - COLUMNAS_ACTUALIZABLES
        if no_permitidas:
            raise ValueError(f"Columnas no actualizables: {sorted(no_permitidas)}")
        asignaciones = ", ".join(
            ["estado = ?", "actualizado_en = CURRENT_TIMESTAMP"] + [f"{c} = ?" for c in columnas]
        )
        marcadores = ", ".join("?" for _ in desde)
        with conexion() as con:
            cursor = con.execute(
                # Seguro: los nombres de columna salen de COLUMNAS_ACTUALIZABLES; los valores van con '?'.
                f"UPDATE ejecuciones_operacion SET {asignaciones} "  # noqa: S608
                f"WHERE clave_idempotencia = ? AND estado IN ({marcadores})",
                (hacia.value, *columnas.values(), clave, *(d.value for d in desde)),
            )
        return cursor.rowcount == 1

    def marcar_procesando(self, clave: str) -> bool:
        """Solo un proceso gana: devuelve False si otro ya la tomó.

        Además exige, en la misma sentencia, que la operación esté en 'ejecutando':
        una operación bloqueada, rechazada o sin aprobar nunca llega a llamar a Belo.
        """
        with conexion() as con:
            cursor = con.execute(
                "UPDATE ejecuciones_operacion "
                "SET estado = 'procesando', actualizado_en = CURRENT_TIMESTAMP "
                "WHERE clave_idempotencia = ? AND estado = 'pendiente' AND EXISTS ("
                "  SELECT 1 FROM operaciones o "
                "  WHERE o.id = ejecuciones_operacion.operacion_id AND o.estado = 'ejecutando')",
                (clave,),
            )
        return cursor.rowcount == 1

    def guardar_referencia(self, clave: str, referencia_externa: str, resultado: dict) -> bool:
        """Guarda el id de Belo (la cotización) mientras se procesa, ANTES de confirmar.

        Si el proceso se corta o Belo no responde al confirmar, con este id se puede preguntar
        a Belo qué pasó con ESA transacción, en vez de adivinar.
        """
        return self._cambiar_estado(
            clave, EstadoEjecucion.PROCESANDO, (EstadoEjecucion.PROCESANDO,),
            referencia_externa=referencia_externa,
            resultado_json=json.dumps(resultado),
        )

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
            # 'pendiente': se interrumpió antes de llamar a Belo, así que no se movió dinero.
            (EstadoEjecucion.PENDIENTE, EstadoEjecucion.PROCESANDO, EstadoEjecucion.DESCONOCIDA),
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
