"""Base de control (``datos/control.sqlite``): usuarios y sesiones por dispositivo.

Es el ``Map<sessionId, UserSession>`` del SessionsService de NestJS, pero persistido: los vigías
necesitan las delegaciones aunque el servidor se reinicie o corra en varias instancias.

Una sesión por dispositivo (el ``tabId`` del proyecto NestJS): cerrar sesión en el celular no corta
la del computador. Estados: vigente → cerrada (la persona cerró) | revocada (Belo rechazó la
delegación) | expirada (el token de renovación del frontend venció sin usarse).
"""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from backend import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id            TEXT PRIMARY KEY,
    sub           TEXT NOT NULL UNIQUE,
    email         TEXT,
    creado_en     TEXT NOT NULL,
    ultimo_acceso TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sesiones (
    id                       TEXT PRIMARY KEY,
    usuario_id               TEXT NOT NULL REFERENCES usuarios (id),
    dispositivo_id           TEXT NOT NULL,
    dispositivo              TEXT NOT NULL DEFAULT '',
    client_id                TEXT NOT NULL,
    belo_refresh_cifrado     TEXT NOT NULL,
    renovacion_hash          TEXT NOT NULL UNIQUE,
    renovacion_vence         TEXT NOT NULL,
    estado                   TEXT NOT NULL CHECK (estado IN ('vigente', 'cerrada', 'revocada', 'expirada')),
    roles_json               TEXT NOT NULL DEFAULT '[]',
    creado_en                TEXT NOT NULL,
    ultima_actividad         TEXT NOT NULL,
    belo_renovado_en         TEXT,
    terminada_en             TEXT,
    motivo                   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sesiones_usuario ON sesiones (usuario_id, estado);
-- Una sola sesión vigente por dispositivo de cada usuario (createOrReconnect).
CREATE UNIQUE INDEX IF NOT EXISTS idx_sesion_vigente_dispositivo
    ON sesiones (usuario_id, dispositivo_id) WHERE estado = 'vigente';
"""

_listas: set[Path] = set()
_candado = threading.Lock()


def ahora() -> str:
    return datetime.now(UTC).isoformat()


def _preparar(ruta: Path) -> None:
    if ruta in _listas:
        return
    with _candado:
        if ruta in _listas:
            return
        ruta.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(ruta)
        try:
            con.executescript(ESQUEMA)
        finally:
            con.close()
        _listas.add(ruta)


@contextmanager
def conexion() -> Iterator[sqlite3.Connection]:
    """Autocommit, WAL y busy_timeout, como ``core.db``. Para varias escrituras: ``transaccion()``."""
    ruta = config.ruta_control()
    _preparar(ruta)
    con = sqlite3.connect(ruta, isolation_level=None, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=5000")
        yield con
    finally:
        con.close()


@contextmanager
def transaccion() -> Iterator[sqlite3.Connection]:
    with conexion() as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
        except BaseException:
            con.execute("ROLLBACK")
            raise
        con.execute("COMMIT")
