"""Las dos llaves del módulo de sesiones.

- Fernet (SESION_CLAVE): cifra los refresh tokens de Belo guardados en la base de control.
- RS256 (SESION_LLAVE_PRIVADA): firma los JWT de sesión. El backend de agentes solo necesitaría la
  pública si este módulo se extrae a otro servicio.

En producción vienen del entorno. Si faltan (desarrollo), se generan una vez en ``datos/sesiones/``
(ignorada por git) con un aviso en el log: así ``uv run backend`` funciona sin configurar nada.
"""

import logging
import os
import threading
from functools import cache
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from backend import config

log = logging.getLogger("backend.sesiones")
_candado = threading.Lock()


def _guardar_secreto(archivo: Path, contenido: bytes) -> None:
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_suffix(".tmp")
    temporal.write_bytes(contenido)
    os.chmod(temporal, 0o600)
    temporal.replace(archivo)


def _de_archivo_o_nueva(archivo: Path, generar) -> bytes:
    with _candado:
        if not archivo.exists():
            log.warning("Se generó %s para desarrollo: en producción usa la variable de entorno", archivo.name)
            _guardar_secreto(archivo, generar())
        return archivo.read_bytes()


@cache
def fernet() -> Fernet:
    clave = config.sesion_clave()
    if clave is None:
        clave = _de_archivo_o_nueva(config.ruta_sesiones() / "clave_fernet", Fernet.generate_key).decode()
    return Fernet(clave.encode() if isinstance(clave, str) else clave)


def _nueva_privada() -> bytes:
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return llave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


@cache
def llave_privada() -> bytes:
    pem = config.sesion_llave_privada()
    if pem is None:
        return _de_archivo_o_nueva(config.ruta_sesiones() / "llave_privada.pem", _nueva_privada)
    return pem.encode()


@cache
def llave_publica() -> bytes:
    privada = serialization.load_pem_private_key(llave_privada(), password=None)
    return privada.public_key().public_bytes(serialization.Encoding.PEM,
                                             serialization.PublicFormat.SubjectPublicKeyInfo)


def cifrar(texto: str) -> str:
    return fernet().encrypt(texto.encode()).decode()


def descifrar(texto: str) -> str:
    return fernet().decrypt(texto.encode()).decode()
