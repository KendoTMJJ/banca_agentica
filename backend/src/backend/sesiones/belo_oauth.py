"""Lo que el módulo de sesiones necesita de Belo: confirmar un token y renovar una delegación.

El token de Belo es un JWT firmado con HS256 (clave que solo tiene Belo): su firma no se puede
verificar aquí. Por eso se leen sus datos sin verificar (emisor, audiencia, vencimiento, ``sub``) y
se CONFIRMA usándolo contra el MCP de Belo: si Belo lo acepta, es auténtico.
"""

import time

import httpx
import jwt

from backend import config
from backend.belo.cliente import ErrorBeloNoDisponible


class TokenBeloInvalido(Exception):
    """Belo no reconoce el token, o no es para este recurso (HTTP 401)."""


class DelegacionRechazada(Exception):
    """Belo rechazó el refresh token: la persona revocó el acceso o la sesión de Belo terminó."""


def _segundos() -> float:
    return float(config.belo_mcp_segundos_llamada())


def leer_datos(token: str) -> dict:
    """Los datos del token de Belo SIN verificar la firma (se confirma después con Belo).

    Rechaza lo que no es para nosotros: otro emisor, otra audiencia, vencido o sin ``sub``.
    """
    try:
        datos = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as error:
        raise TokenBeloInvalido("no es un JWT") from error
    audiencia = datos.get("aud")
    audiencias = audiencia if isinstance(audiencia, list) else [audiencia]
    if datos.get("iss") != config.belo_auth_url():
        raise TokenBeloInvalido("otro emisor")
    if config.belo_recurso() not in audiencias:
        raise TokenBeloInvalido("otra audiencia")
    if not datos.get("sub") or float(datos.get("exp", 0)) <= time.time():
        raise TokenBeloInvalido("vencido o sin sub")
    return datos


def confirmar(token: str) -> None:
    """Belo acepta el token (un ``initialize`` de MCP con él). 401/403 → inválido; otra falla → no disponible."""
    cuerpo = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "banca-agentica-sesiones", "version": "0.1"}}}
    encabezados = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
    try:
        with httpx.Client(timeout=_segundos()) as cliente:
            respuesta = cliente.post(config.belo_mcp_url(), json=cuerpo, headers=encabezados)
            if (sesion := respuesta.headers.get("mcp-session-id")) and respuesta.status_code < 300:
                # Se cierra enseguida: solo era para confirmar el token.
                cliente.delete(config.belo_mcp_url(), headers={**encabezados, "Mcp-Session-Id": sesion})
    except httpx.HTTPError as error:
        raise ErrorBeloNoDisponible(f"No se pudo confirmar la sesión con Belo ({type(error).__name__})") from error
    if respuesta.status_code in (401, 403):
        raise TokenBeloInvalido("Belo rechazó el token")
    if respuesta.status_code >= 300:
        raise ErrorBeloNoDisponible(f"Belo respondió {respuesta.status_code} al confirmar la sesión")


def renovar(refresh_token: str, client_id: str) -> dict:
    """Pide a Belo un token de acceso nuevo con la delegación. Devuelve la respuesta (access_token,
    expires_in y, si Belo rota, un refresh_token nuevo que hay que guardar)."""
    datos = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id,
             "resource": config.belo_recurso()}
    try:
        with httpx.Client(timeout=_segundos()) as cliente:
            respuesta = cliente.post(f"{config.belo_auth_url()}/oauth/token", data=datos,
                                     headers={"Accept": "application/json"})
    except httpx.HTTPError as error:
        raise ErrorBeloNoDisponible(f"No se pudo renovar el acceso a Belo ({type(error).__name__})") from error
    if respuesta.status_code in (400, 401):
        raise DelegacionRechazada("Belo rechazó la delegación")
    if respuesta.status_code >= 300:
        raise ErrorBeloNoDisponible(f"Belo respondió {respuesta.status_code} al renovar el acceso")
    cuerpo = respuesta.json()
    if not cuerpo.get("access_token"):
        raise ErrorBeloNoDisponible("Belo no devolvió un token de acceso")
    return cuerpo
