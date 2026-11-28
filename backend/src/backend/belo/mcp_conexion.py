"""Conexión al MCP de Belo (https://b2b.belo.app/mcp) con OAuth.

El cliente se registra solo (registro dinámico de OAuth): no hay client ID ni secreto. El login lo
hace la persona en el navegador; el token queda en ``backend/datos/belo_oauth.json`` (ignorado por
git, nunca al repo) y se renueva solo.

Para conectar y ver las herramientas del MCP (no ejecuta ninguna):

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
import webbrowser
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar
from urllib.parse import parse_qs, urlparse

from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from backend import config

# Todo sale de backend/.env (ver backend/config.py).
URL_MCP = config.belo_mcp_url()
PUERTO_CALLBACK = config.belo_mcp_puerto_callback()
DATOS = config.ruta_datos()                                   # ignorada por git
ARCHIVO_TOKENS = config.belo_archivo_tokens()
ARCHIVO_HERRAMIENTAS = DATOS / "belo_herramientas.json"
SEGUNDOS_LOGIN = config.belo_mcp_segundos_login()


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


# ---------------------------------------------------------------- el login en el navegador


class _Callback(BaseHTTPRequestHandler):
    """Recibe la redirección de OAuth en http://127.0.0.1:<puerto>/callback."""

    resultado: ClassVar[dict] = {}

    def do_GET(self):
        consulta = parse_qs(urlparse(self.path).query)
        if urlparse(self.path).path != "/callback":
            self.send_response(404)
            self.end_headers()
            return
        if "code" in consulta:
            type(self).resultado = {"code": consulta["code"][0], "state": consulta.get("state", [None])[0]}
            mensaje = "Listo: Belo quedó conectado. Ya puedes cerrar esta pestaña y volver a la terminal."
        else:
            type(self).resultado = {"error": consulta.get("error", ["desconocido"])[0]}
            mensaje = "No se pudo conectar con Belo. Vuelve a la terminal para ver el detalle."
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<html><body><p>{mensaje}</p></body></html>".encode())

    def log_message(self, *_):  # sin ruido en la terminal (y sin imprimir el código)
        return


async def _abrir_navegador(url: str) -> None:
    print("\nSe abre el login de Belo en tu navegador. Si no se abre, entra a:\n" + url + "\n")
    webbrowser.open(url)


async def _esperar_callback() -> tuple[str, str | None]:
    """Levanta un servidor solo en 127.0.0.1 y espera el código de autorización."""
    _Callback.resultado = {}
    servidor = HTTPServer(("127.0.0.1", PUERTO_CALLBACK), _Callback)
    servidor.timeout = 1

    def atender() -> None:
        restantes = SEGUNDOS_LOGIN
        while not _Callback.resultado and restantes > 0:
            servidor.handle_request()
            restantes -= 1

    try:
        await asyncio.to_thread(atender)
    finally:
        servidor.server_close()
    if "code" not in _Callback.resultado:
        raise RuntimeError(f"El login de Belo no terminó: {_Callback.resultado.get('error', 'tiempo agotado')}")
    return _Callback.resultado["code"], _Callback.resultado.get("state")


def proveedor_oauth(almacen: TokenStorage | None = None) -> OAuthClientProvider:
    metadatos = OAuthClientMetadata(
        client_name="Banca agéntica (hackathon)",
        redirect_uris=[f"http://127.0.0.1:{PUERTO_CALLBACK}/callback"],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",  # noqa: S106 - no es una clave: cliente público con PKCE
    )
    return OAuthClientProvider(
        server_url=URL_MCP, client_metadata=metadatos, storage=almacen or AlmacenTokens(),
        redirect_handler=_abrir_navegador, callback_handler=_esperar_callback, timeout=SEGUNDOS_LOGIN,
    )


@asynccontextmanager
async def sesion_belo(almacen: TokenStorage | None = None):
    """Sesión MCP lista para usar. Si no hay token (o venció sin poder renovarse), pide login."""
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
