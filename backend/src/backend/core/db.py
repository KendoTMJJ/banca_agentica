"""Conexión a SQLite y creación de tablas.

Cada llamada abre su propia conexión (barato en SQLite) para que varios hilos
no compartan una transacción. WAL + busy_timeout permiten lecturas y escrituras
concurrentes sin errores de "database is locked".
"""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from backend import config, contexto

RAIZ_BACKEND = config.RAIZ_BACKEND

_ruta: Path | None = None
# Bases de usuario ya creadas en este proceso (la de cada persona se crea al primer uso).
_inicializadas: set[Path] = set()
_candado_inicializar = threading.Lock()

ESQUEMA = """
CREATE TABLE IF NOT EXISTS operaciones (
    id                 TEXT PRIMARY KEY,
    clave_idempotencia TEXT NOT NULL UNIQUE,
    thread_id          TEXT NOT NULL,
    agente             TEXT NOT NULL,
    tipo               TEXT NOT NULL,
    monto              TEXT NOT NULL,
    moneda             TEXT NOT NULL,
    moneda_destino     TEXT,
    origen             TEXT NOT NULL,
    destino            TEXT NOT NULL,
    motivo             TEXT NOT NULL,
    estado             TEXT NOT NULL,
    decision           TEXT,
    regla_aplicada     TEXT,
    explicacion        TEXT,
    resultado_json     TEXT,
    creado_en          TEXT NOT NULL,
    decidido_en        TEXT,
    ejecutado_en       TEXT,
    ingreso_id         TEXT
);
CREATE INDEX IF NOT EXISTS idx_operaciones_estado ON operaciones (estado);
CREATE INDEX IF NOT EXISTS idx_operaciones_thread ON operaciones (thread_id);

CREATE TABLE IF NOT EXISTS ingresos (
    id          TEXT PRIMARY KEY,
    monto       TEXT NOT NULL,
    moneda      TEXT NOT NULL,
    cliente     TEXT NOT NULL,
    descripcion TEXT NOT NULL,
    creado_en   TEXT NOT NULL,
    referencia_externa TEXT
);

CREATE TABLE IF NOT EXISTS ejecuciones_operacion (
    id                 TEXT PRIMARY KEY,
    operacion_id       TEXT NOT NULL UNIQUE,
    clave_idempotencia TEXT NOT NULL UNIQUE,
    hash_payload       TEXT NOT NULL,
    estado             TEXT NOT NULL CHECK (estado IN
                       ('pendiente', 'procesando', 'completada', 'fallida', 'desconocida')),
    referencia_externa TEXT,
    resultado_json     TEXT,
    creado_en          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actualizado_en     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reglas (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    datos_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bitacora (
    id           TEXT PRIMARY KEY,
    operacion_id TEXT NOT NULL,
    tipo         TEXT NOT NULL,
    mensaje      TEXT NOT NULL,
    fecha        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bitacora_operacion ON bitacora (operacion_id);

-- Lo que producen los agentes para mostrar (análisis de facturas, simulaciones, respuestas).
CREATE TABLE IF NOT EXISTS analisis (
    id         TEXT PRIMARY KEY,
    tipo       TEXT NOT NULL,
    datos_json TEXT NOT NULL,
    fecha      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analisis_tipo ON analisis (tipo, fecha);

-- De qué cliente es cada cobro de Belo (Belo no lo dice): lo sugiere el agente, lo confirma la persona.
CREATE TABLE IF NOT EXISTS conciliaciones (
    ingreso_id TEXT PRIMARY KEY,
    cliente    TEXT,
    estado     TEXT NOT NULL CHECK (estado IN ('sugerida', 'confirmada')),
    confianza  TEXT,
    motivo     TEXT NOT NULL DEFAULT '',
    fecha      TEXT NOT NULL
);

-- Quién es cada belotag (lo dijo Belo con el nombre, o lo confirmó la persona) y de qué belotag
-- vino cada cobro. Con eso, el próximo cobro del mismo cliente se reconoce solo.
CREATE TABLE IF NOT EXISTS clientes_belotag (
    belotag TEXT PRIMARY KEY,
    cliente TEXT NOT NULL,
    fecha   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS belotag_de_ingreso (
    ingreso_id TEXT PRIMARY KEY,
    belotag    TEXT NOT NULL
);
"""


def ruta_bd() -> Path:
    """La base del usuario actual (``datos/usuarios/<id>/banca.sqlite``) o, sin usuario, la de siempre.
    ``configurar_bd`` (pruebas) manda solo sin usuario: con usuario, cada uno siempre en su carpeta."""
    if _ruta is not None and contexto.usuario() is None:
        return _ruta
    return config.ruta_bd()


def configurar_bd(ruta: str | Path) -> None:
    """Cambia la base de datos (lo usan las pruebas con una ruta temporal)."""
    global _ruta
    _ruta = Path(ruta)


@contextmanager
def _abrir(ruta: Path) -> Iterator[sqlite3.Connection]:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, isolation_level=None, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=5000")
        yield con
    finally:
        con.close()


def _asegurar_esquema(ruta: Path) -> None:
    """La base de un usuario nuevo se crea con todas sus tablas la primera vez que se abre."""
    if contexto.usuario() is None or ruta in _inicializadas:
        return
    with _candado_inicializar:
        if ruta in _inicializadas:
            return
        with _abrir(ruta) as con:
            con.executescript(ESQUEMA)
            _migrar(con)
        _inicializadas.add(ruta)


@contextmanager
def conexion() -> Iterator[sqlite3.Connection]:
    """Conexión en modo autocommit. Para transacciones explícitas: BEGIN IMMEDIATE ... COMMIT."""
    ruta = ruta_bd()
    _asegurar_esquema(ruta)
    with _abrir(ruta) as con:
        yield con


@contextmanager
def transaccion() -> Iterator[sqlite3.Connection]:
    """Todo lo que se haga con esta conexión se guarda junto o no se guarda nada."""
    with conexion() as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
        except BaseException:
            con.execute("ROLLBACK")
            raise
        con.execute("COMMIT")


def inicializar_bd() -> None:
    """Crea las tablas si no existen. Se llama al arrancar la API y en las pruebas."""
    ruta = ruta_bd()
    with _abrir(ruta) as con:
        con.executescript(ESQUEMA)
        _migrar(con)
    if contexto.usuario() is not None:
        _inicializadas.add(ruta)


TABLAS_DE_DATOS = ("bitacora", "ejecuciones_operacion", "operaciones", "ingresos", "reglas", "analisis", "conciliaciones",
                   "clientes_belotag", "belotag_de_ingreso")


def reiniciar_bd() -> None:
    """SOLO para la demo: borra todos los datos (operaciones, ingresos, ejecuciones,
    bitácora y reglas) en una transacción. Las tablas quedan, vacías."""
    inicializar_bd()
    with transaccion() as con:
        for tabla in TABLAS_DE_DATOS:
            # Seguro: los nombres salen de la tupla constante TABLAS_DE_DATOS.
            con.execute(f"DELETE FROM {tabla}")  # noqa: S608


def _migrar(con: sqlite3.Connection) -> None:
    """Agrega columnas nuevas a bases creadas con una versión anterior del esquema."""
    columnas = {fila["name"] for fila in con.execute("PRAGMA table_info(operaciones)")}
    if "ingreso_id" not in columnas:
        con.execute("ALTER TABLE operaciones ADD COLUMN ingreso_id TEXT")
    con.execute("CREATE INDEX IF NOT EXISTS idx_operaciones_ingreso ON operaciones (ingreso_id)")
    columnas = {fila["name"] for fila in con.execute("PRAGMA table_info(ingresos)")}
    if "referencia_externa" not in columnas:
        con.execute("ALTER TABLE ingresos ADD COLUMN referencia_externa TEXT")
    # Un depósito de Belo = un ingreso, aunque se detecte dos veces o desde dos hilos a la vez.
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ingresos_referencia ON ingresos (referencia_externa) "
                "WHERE referencia_externa IS NOT NULL")
