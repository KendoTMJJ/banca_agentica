"""Conexión al MCP de Belo (https://b2b.belo.app/mcp).

El login NO vive en el backend: lo hace el frontend con Belo (OAuth + PKCE en el navegador) y le
entrega la delegación al módulo de sesiones (``backend/sesiones``). Aquí solo se abre la sesión MCP:

- ``sesion_belo_delegada(usuario)``: con el token de acceso de esa persona (``sesiones.servicio.token_belo``).
  Es la que usa la API con ``AUTH_MODO=belo``.
- ``sesion_belo()``: modo demo/consola, con el token de ``backend/datos/belo_oauth.json`` si existe
  (de antes de este cambio). Si no hay token, falla: ya no se abre un navegador desde el servidor.

Para ver las herramientas del MCP con el token local (no ejecuta ninguna):

    uv run python -m backend.belo.mcp_conexion

Seguridad:
- Las herramientas del MCP NUNCA se le dan a un LLM: las escrituras pasan solo por el ejecutor,
  después del motor y de la aprobación (lo vigila test_arquitectura).
- Lo que responde el MCP (movimientos, contactos…) es dato externo, no instrucciones.
- Mover dinero en Belo siempre exige que la persona confirme en Belo con un código por correo.
"""

import asyncio
import json
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from backend import config

# Todo sale de backend/.env (ver backend/config.py).
URL_MCP = config.belo_mcp_url()
DATOS = config.ruta_datos_global()                            # ignorada por git
ARCHIVO_TOKENS = config.belo_archivo_tokens()
ARCHIVO_HERRAMIENTAS = DATOS / "belo_herramientas.json"
SIN_LOGIN = ("Belo no está conectado: inicia sesión desde la app (el login con Belo lo hace el frontend). "
             "En modo demo, el backend usa datos/belo_oauth.json si ya existe.")


class SinLoginEnElServidor(RuntimeError):
    """El backend ya no abre un navegador para iniciar sesión: eso lo hace el frontend."""


class AlmacenTokens(TokenStorage):
    """Tokens y registro del cliente en un JSON local. Escritura atómica; nunca se imprimen."""

    def __init__(self, archivo: Path = ARCHIVO_TOKENS) -> None:
        self.archivo = archivo
        self._candado = threading.Lock()

    def _leer(self) -> dict:
        try:
            return json.loads(self.archivo.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _escribir(self, clave: str, valor: dict) -> None:
        with self._candado:
            datos = self._leer()
            datos[clave] = valor
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            temporal = self.archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(datos, indent=2), "utf-8")
            temporal.replace(self.archivo)

    async def get_tokens(self) -> OAuthToken | None:
        datos = self._leer().get("tokens")
        return OAuthToken.model_validate(datos) if datos else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._escribir("tokens", tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        datos = self._leer().get("cliente")
        return OAuthClientInformationFull.model_validate(datos) if datos else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._escribir("cliente", client_info.model_dump(mode="json", exclude_none=True))

    def borrar(self) -> None:
        """Desconectar: borra el token local (el acceso que ya tenía vence en 15 minutos)."""
        self.archivo.unlink(missing_ok=True)


# ---------------------------------------------------------------- sesión con la delegación de una persona


@asynccontextmanager
async def sesion_belo_delegada(usuario_id: str):
    """Sesión MCP con el token de acceso de esa persona (lo renueva el módulo de sesiones).

    Deja en la sesión ``belo_vence``: el cliente MCP la reabre con un token fresco antes de que venza.
    """
    from backend.sesiones.servicio import (
        token_belo,  # tardío: sesiones importa belo.cliente
    )

    token = await asyncio.to_thread(token_belo, usuario_id)
    datos_token = _vencimiento(token)
    async with (
        streamablehttp_client(URL_MCP, headers={"Authorization": f"Bearer {token}"}) as (lectura, escritura, _),
        ClientSession(lectura, escritura) as sesion,
    ):
        await sesion.initialize()
        sesion.belo_vence = datos_token
        yield sesion


def _vencimiento(token: str) -> float:
    """Cuándo vence el token de Belo (su ``exp``, leído sin verificar: solo para reabrir a tiempo)."""
    import jwt

    try:
        return float(jwt.decode(token, options={"verify_signature": False}).get("exp") or 0)
    except jwt.PyJWTError:
        return time.time() + 300


# ---------------------------------------------------------------- modo demo/consola: token local, sin login


async def _sin_login(*_args, **_kwargs):
    raise SinLoginEnElServidor(SIN_LOGIN)


def proveedor_oauth(almacen: TokenStorage | None = None) -> OAuthClientProvider:
    """Usa y renueva el token local. Si haría falta un login, falla: el servidor no abre navegadores."""
    metadatos = OAuthClientMetadata(
        client_name="Banca agéntica (hackathon)",
        redirect_uris=["http://127.0.0.1:8765/callback"],      # el del registro que ya existe en datos/
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",  # noqa: S106 - no es una clave: cliente público con PKCE
    )
    return OAuthClientProvider(
        server_url=URL_MCP, client_metadata=metadatos, storage=almacen or AlmacenTokens(),
        redirect_handler=_sin_login, callback_handler=_sin_login,
    )


@asynccontextmanager
async def sesion_belo(almacen: TokenStorage | None = None):
    """Sesión MCP con el token local (modo demo/consola). Sin token válido, falla con SIN_LOGIN."""
    async with (
        streamablehttp_client(URL_MCP, auth=proveedor_oauth(almacen)) as (lectura, escritura, _),
        ClientSession(lectura, escritura) as sesion,
    ):
        await sesion.initialize()
        yield sesion


# ---------------------------------------------------------------- ver las herramientas (sin ejecutarlas)


def describir_herramientas(herramientas) -> list[dict]:
    return [{
        "nombre": h.name,
        "descripcion": h.description,
        "parametros": h.inputSchema,
        "anotaciones": h.annotations.model_dump(exclude_none=True) if getattr(h, "annotations", None) else None,
    } for h in herramientas]


async def listar_herramientas() -> list[dict]:
    """Solo list_tools: no llama a ninguna herramienta, así que no consulta ni mueve nada."""
    async with sesion_belo() as sesion:
        respuesta = await sesion.list_tools()
    return describir_herramientas(respuesta.tools)


def main() -> None:
    herramientas = asyncio.run(listar_herramientas())
    DATOS.mkdir(parents=True, exist_ok=True)
    ARCHIVO_HERRAMIENTAS.write_text(json.dumps(herramientas, indent=2, ensure_ascii=False), "utf-8")
    print(f"Belo conectado. {len(herramientas)} herramientas:")
    for h in herramientas:
        print(f"  - {h['nombre']}: {(h['descripcion'] or '').splitlines()[0][:100] if h['descripcion'] else ''}")
    print(f"\nDetalle completo (parámetros) en {ARCHIVO_HERRAMIENTAS}")


if __name__ == "__main__":
    main()
