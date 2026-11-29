"""Conexión al MCP de Belo: el servidor no abre logins; token local del modo demo; listado sin ejecutar."""

import asyncio
from types import SimpleNamespace

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from backend.belo import mcp_conexion as conexion


def test_los_tokens_se_guardan_y_se_leen(tmp_path):
    almacen = conexion.AlmacenTokens(tmp_path / "belo_oauth.json")
    assert asyncio.run(almacen.get_tokens()) is None and asyncio.run(almacen.get_client_info()) is None
    token = OAuthToken(access_token="falso", token_type="Bearer", refresh_token="r")  # noqa: S106 - de prueba
    asyncio.run(almacen.set_tokens(token))
    asyncio.run(almacen.set_client_info(OAuthClientInformationFull(
        client_id="cliente-1", redirect_uris=["http://127.0.0.1:8765/callback"])))
    assert asyncio.run(almacen.get_tokens()) == token
    assert asyncio.run(almacen.get_client_info()).client_id == "cliente-1"
    almacen.borrar()
    assert asyncio.run(almacen.get_tokens()) is None


def test_los_tokens_viven_en_una_carpeta_ignorada_por_git():
    assert conexion.ARCHIVO_TOKENS.parent.name == "datos"
    assert conexion.ARCHIVO_TOKENS.parent.parent.name == "backend"


def test_el_servidor_ya_no_abre_un_login():
    """Si haría falta iniciar sesión, falla con la indicación: el login lo hace el frontend."""
    proveedor = conexion.proveedor_oauth(conexion.AlmacenTokens())
    with pytest.raises(conexion.SinLoginEnElServidor, match="inicia sesión desde la app"):
        asyncio.run(proveedor.context.redirect_handler("https://bifrost.belo.app/oauth/authorize"))
    with pytest.raises(conexion.SinLoginEnElServidor):
        asyncio.run(proveedor.context.callback_handler())
    assert not hasattr(conexion, "webbrowser") and not hasattr(conexion, "HTTPServer")


def test_describir_herramientas():
    herramienta = SimpleNamespace(name="consultar_saldos", description="Saldos de la cuenta",
                                  inputSchema={"type": "object"}, annotations=None)
    assert conexion.describir_herramientas([herramienta]) == [{
        "nombre": "consultar_saldos", "descripcion": "Saldos de la cuenta",
        "parametros": {"type": "object"}, "anotaciones": None}]


def test_el_cliente_oauth_local_es_publico():
    proveedor = conexion.proveedor_oauth(conexion.AlmacenTokens())
    assert proveedor.context.client_metadata.token_endpoint_auth_method == "none"  # noqa: S105 - sin secreto
