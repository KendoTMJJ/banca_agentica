"""Quién es el usuario de lo que se está haciendo ahora (una petición, un ciclo de un vigía).

El backend es multiusuario con una carpeta de datos por persona (``datos/usuarios/<id>/``): su base,
sus checkpoints, el estado de su simulador. El usuario viaja en una ``ContextVar``, así que las
consultas SQL y los agentes no cambian: ``conexion()``, ``obtener_belo()`` y ``obtener_grafo()``
miran este contexto.

Sin usuario (``None``) se usan las rutas de siempre (``datos/banca.sqlite``…): es el modo demo
(``AUTH_MODO=demo``), el de las pruebas y el de los scripts de consola.

Sin imports del proyecto: lo usan ``config`` y el resto sin riesgo de import circular.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_usuario: ContextVar[str | None] = ContextVar("usuario", default=None)

# Ids que genera el módulo de sesiones (hex). Se valida igual: el id termina en una ruta de disco.
_ID_VALIDO = re.compile(r"^[a-z0-9]{8,64}$")


def usuario() -> str | None:
    """El id del usuario actual, o None (modo demo, pruebas, consola)."""
    return _usuario.get()


def validar_id(usuario_id: str) -> str:
    if not _ID_VALIDO.match(usuario_id or ""):
        raise ValueError("id de usuario inválido")
    return usuario_id


@contextmanager
def como_usuario(usuario_id: str | None) -> Iterator[None]:
    """Todo lo que corra dentro (también en hilos que copien el contexto) es de ese usuario."""
    marca = _usuario.set(None if usuario_id is None else validar_id(usuario_id))
    try:
        yield
    finally:
        _usuario.reset(marca)


def fijar(usuario_id: str | None):
    """Para la dependencia de FastAPI: fija el usuario y devuelve la marca para ``restaurar``."""
    return _usuario.set(None if usuario_id is None else validar_id(usuario_id))


def restaurar(marca) -> None:
    _usuario.reset(marca)
