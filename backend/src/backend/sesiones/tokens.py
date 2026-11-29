"""JWT de sesión propios (RS256): los emite este módulo, los verifica cualquiera con la llave pública.

Equivale a ``jwt.sign`` / ``jwt.verify(token, JWT_SECRET)`` del proyecto NestJS, con firma asimétrica:
si el módulo de sesiones pasa a ser un servicio aparte, el backend de agentes solo guarda la pública.
"""

from datetime import UTC, datetime, timedelta

import jwt

from backend import config
from backend.sesiones import llaves

EMISOR = "banca-agentica-sesiones"
AUDIENCIA = "banca-agentica-api"


class TokenInvalido(Exception):
    """Firma, emisor, audiencia o vencimiento no válidos (HTTP 401)."""


def emitir(usuario_id: str, sesion_id: str, email: str | None) -> tuple[str, int]:
    """(jwt, segundos de vida)."""
    vida = int(config.sesion_minutos_acceso() * 60)
    ahora = datetime.now(UTC)
    datos = {"iss": EMISOR, "aud": AUDIENCIA, "sub": usuario_id, "sid": sesion_id,
             "email": email, "iat": ahora, "exp": ahora + timedelta(seconds=vida)}
    return jwt.encode(datos, llaves.llave_privada(), algorithm="RS256"), vida


def verificar(token: str) -> dict:
    """Los datos del JWT si es válido. Solo RS256: nunca acepta "none" ni HS256 con la pública."""
    try:
        return jwt.decode(token, llaves.llave_publica(), algorithms=["RS256"], audience=AUDIENCIA,
                          issuer=EMISOR, options={"require": ["exp", "iat", "sub", "sid"]})
    except jwt.PyJWTError as error:
        raise TokenInvalido(type(error).__name__) from error
