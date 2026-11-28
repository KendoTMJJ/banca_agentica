"""Conexión al MCP de Belo: tokens guardados fuera del repo, login local y listado sin ejecutar nada."""

import asyncio
import threading
import time
import urllib.request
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


def test_el_callback_recibe_el_codigo_solo_en_localhost(monkeypatch):
    monkeypatch.setattr(conexion, "PUERTO_CALLBACK", 8799)
    monkeypatch.setattr(conexion, "SEGUNDOS_LOGIN", 10)
    resultado = {}

    def esperar():
        resultado["valor"] = asyncio.run(conexion._esperar_callback())

    hilo = threading.Thread(target=esperar)
    hilo.start()
    time.sleep(0.3)
    respuesta = urllib.request.urlopen("http://127.0.0.1:8799/callback?code=abc&state=xyz", timeout=5)
    hilo.join(timeout=5)
    assert respuesta.status == 200 and "Belo quedó conectado" in respuesta.read().decode()
    assert resultado["valor"] == ("abc", "xyz")


def test_si_la_persona_cancela_el_login_falla_con_el_motivo(monkeypatch):
    monkeypatch.setattr(conexion, "PUERTO_CALLBACK", 8798)
    monkeypatch.setattr(conexion, "SEGUNDOS_LOGIN", 10)
    errores = {}

    def esperar():
        try:
            asyncio.run(conexion._esperar_callback())
        except RuntimeError as error:
            errores["mensaje"] = str(error)

    hilo = threading.Thread(target=esperar)
    hilo.start()
    time.sleep(0.3)
    urllib.request.urlopen("http://127.0.0.1:8798/callback?error=access_denied", timeout=5)
    hilo.join(timeout=5)
    assert "access_denied" in errores["mensaje"]


def test_describir_herramientas():
    herramienta = SimpleNamespace(name="consultar_saldos", description="Saldos de la cuenta",
                                  inputSchema={"type": "object"}, annotations=None)
    assert conexion.describir_herramientas([herramienta]) == [{
        "nombre": "consultar_saldos", "descripcion": "Saldos de la cuenta",
        "parametros": {"type": "object"}, "anotaciones": None}]


def test_el_cliente_oauth_es_publico_y_redirige_a_localhost():
    proveedor = conexion.proveedor_oauth(conexion.AlmacenTokens())
    metadatos = proveedor.context.client_metadata
    assert metadatos.token_endpoint_auth_method == "none"  # noqa: S105 - cliente público, sin secreto
    assert [str(u) for u in metadatos.redirect_uris] == [f"http://127.0.0.1:{conexion.PUERTO_CALLBACK}/callback"]


@pytest.mark.parametrize("ruta", ["/otra", "/"])
def test_el_callback_ignora_otras_rutas(monkeypatch, ruta):
    monkeypatch.setattr(conexion, "PUERTO_CALLBACK", 8797)
    monkeypatch.setattr(conexion, "SEGUNDOS_LOGIN", 2)
    hilo = threading.Thread(target=lambda: pytest.raises(RuntimeError, asyncio.run, conexion._esperar_callback()))
    hilo.start()
    time.sleep(0.3)
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(f"http://127.0.0.1:8797{ruta}", timeout=5)
    hilo.join(timeout=5)
