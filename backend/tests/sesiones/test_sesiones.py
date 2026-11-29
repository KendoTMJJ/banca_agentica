"""Módulo de sesiones y multiusuario: identidad, sesiones por dispositivo, delegación y aislamiento.

Belo no se llama nunca: ``confirmar`` y ``renovar`` se reemplazan. Lo que importa probar aquí es que
una persona nunca vea ni toque los datos de otra, y que una sesión cerrada corte el acceso al instante.
"""

import time
from decimal import Decimal

import jwt
import pytest
from fastapi.testclient import TestClient

from backend import belo as paquete_belo
from backend import config, contexto
from backend.agentes import grafo as modulo_grafo
from backend.core.reglas import guardar_reglas, obtener_reglas
from backend.sesiones import belo_oauth, servicio, tokens

ISS, AUD = "https://bifrost.belo.app", "https://b2b.belo.app"


def token_belo_falso(sub: str, exp_en: float = 3600, **extra) -> str:
    """Un JWT con la forma del de Belo (HS256 con una clave cualquiera: aquí no se verifica la firma)."""
    datos = {"iss": ISS, "aud": AUD, "sub": sub, "exp": int(time.time() + exp_en), "email": f"{sub}@correo.test",
             "roles": ["usuario"], **extra}
    return jwt.encode(datos, "clave-de-prueba-que-no-es-de-belo-1234567890", algorithm="HS256")


@pytest.fixture(autouse=True)
def entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("RUTA_DATOS", str(tmp_path / "datos"))
    monkeypatch.delenv("RUTA_CONTROL", raising=False)
    monkeypatch.setattr(paquete_belo, "_por_usuario", {})
    monkeypatch.setattr(modulo_grafo, "_grafos", {})
    monkeypatch.setattr(servicio, "_tokens_belo", {})
    monkeypatch.setattr(servicio, "_ultimo_toque", {})
    monkeypatch.setattr(belo_oauth, "confirmar", lambda token: None)     # Belo "acepta" el token


@pytest.fixture
def renovaciones(monkeypatch):
    """Belo renueva la delegación (y la rota). Guarda qué refresh tokens recibió."""
    recibidos = []

    def renovar(refresh, client_id):
        recibidos.append(refresh)
        return {"access_token": token_belo_falso("persona-a"), "expires_in": 3600,
                "refresh_token": f"rotado-{len(recibidos)}"}

    monkeypatch.setattr(belo_oauth, "renovar", renovar)
    return recibidos


def iniciar(sub: str = "persona-a", dispositivo: str = "celular-123456") -> servicio.Inicio:
    return servicio.iniciar(token_belo_falso(sub), f"refresh-de-{sub}", "cliente-belo", dispositivo, "Celular")


# ---------------------------------------------------------------- contexto y aislamiento


@pytest.mark.parametrize("malo", ["../otro", "con espacio", "corto", "A" * 10, ""])
def test_un_id_que_no_es_seguro_como_carpeta_se_rechaza(malo):
    with pytest.raises(ValueError), contexto.como_usuario(malo):
        pass


def test_cada_persona_tiene_su_carpeta_y_sin_usuario_son_las_rutas_de_siempre(monkeypatch):
    monkeypatch.setenv("RUTA_BD", "otra/fija.sqlite")
    base = config.ruta_datos_global()
    assert config.ruta_bd().name == "fija.sqlite"                     # sin usuario: respeta RUTA_BD
    with contexto.como_usuario("aaaaaaaa11111111"):
        assert config.ruta_bd() == base / "usuarios" / "aaaaaaaa11111111" / "banca.sqlite"   # con usuario: nunca la fija
        assert config.ruta_checkpoints().parent == base / "usuarios" / "aaaaaaaa11111111"
    assert config.ruta_control() == base / "control.sqlite"


def _con_limite(reglas, monto: str):
    limite = reglas.pagos.limite_sin_aprobacion.model_copy(update={"monto": Decimal(monto)})
    return reglas.model_copy(update={"pagos": reglas.pagos.model_copy(update={"limite_sin_aprobacion": limite})})


def _limite() -> Decimal:
    return obtener_reglas().pagos.limite_sin_aprobacion.monto


def test_lo_que_guarda_una_persona_no_lo_ve_otra():
    a, b = "aaaaaaaa11111111", "bbbbbbbb22222222"
    with contexto.como_usuario(a):
        guardar_reglas(_con_limite(obtener_reglas(), "777"))
        assert _limite() == Decimal(777)
    with contexto.como_usuario(b):
        assert _limite() != Decimal(777)                            # base propia, recién creada
    assert _limite() != Decimal(777)                                # ni el usuario único del modo demo


def test_cada_persona_tiene_su_simulador_de_belo():
    a, b = "aaaaaaaa11111111", "bbbbbbbb22222222"
    with contexto.como_usuario(a):
        belo_a = paquete_belo.obtener_belo()
        belo_a.simular_deposito("100.00", "USD", "")
        assert paquete_belo.obtener_belo() is belo_a                   # una instancia por persona
    with contexto.como_usuario(b):
        belo_b = paquete_belo.obtener_belo()
        assert belo_b is not belo_a
        saldo_b = _usd(belo_b)
    assert _usd(belo_a) == saldo_b + Decimal("100.00")


def _usd(cliente) -> Decimal:
    return next(Decimal(str(s["disponible"])) for s in cliente.obtener_saldos() if s["cuenta"] == "cuenta_usd")


# ---------------------------------------------------------------- ciclo de vida de la sesión


def test_iniciar_registra_a_la_persona_y_emite_un_jwt_propio():
    inicio = iniciar()
    datos = tokens.verificar(inicio.token_acceso)
    assert datos["sub"] == inicio.usuario_id == servicio.usuario_id_de("persona-a")
    assert datos["sid"] == inicio.sesion_id and inicio.email == "persona-a@correo.test"
    assert "persona-a" not in inicio.usuario_id                         # el sub de Belo no queda en rutas


def test_el_mismo_dispositivo_reconecta_su_sesion_y_otro_abre_una_nueva():
    primera = iniciar(dispositivo="celular-123456")
    otra_vez = iniciar(dispositivo="celular-123456")
    computador = iniciar(dispositivo="computador-99")
    assert otra_vez.sesion_id == primera.sesion_id                    # createOrReconnect
    assert computador.sesion_id != primera.sesion_id
    assert {s["estado"] for s in servicio.sesiones_de(primera.usuario_id)} == {"vigente"}


@pytest.mark.parametrize("token", [None, "", "no-es-jwt"])
def test_un_login_sin_datos_validos_se_rechaza(token):
    with pytest.raises((belo_oauth.TokenBeloInvalido, servicio.SesionInvalida)):
        servicio.iniciar(token or "", "refresh", "cliente", "dispositivo-1", "")


@pytest.mark.parametrize("cambio", [{"iss": "https://otro.example"}, {"aud": "https://otro-recurso"}, {"exp_en": -10}])
def test_un_token_de_belo_de_otro_emisor_audiencia_o_vencido_se_rechaza(cambio):
    exp_en = cambio.pop("exp_en", 3600)
    with pytest.raises(belo_oauth.TokenBeloInvalido):
        servicio.iniciar(token_belo_falso("persona-a", exp_en, **cambio), "refresh", "cliente", "dispositivo-1")


def test_renovar_rota_el_token_y_el_usado_deja_de_servir():
    inicio = iniciar()
    nuevo = servicio.renovar(inicio.token_renovacion)
    assert nuevo.sesion_id == inicio.sesion_id and nuevo.token_renovacion != inicio.token_renovacion
    with pytest.raises(servicio.SesionInvalida):
        servicio.renovar(inicio.token_renovacion)


def test_cerrar_sesion_corta_el_jwt_al_instante_solo_en_ese_dispositivo():
    celular = iniciar(dispositivo="celular-123456")
    computador = iniciar(dispositivo="computador-99")
    servicio.cerrar(celular.usuario_id, celular.sesion_id)
    with pytest.raises(servicio.SesionInvalida):
        servicio.autorizar_sesion(celular.token_acceso)               # aunque el JWT no haya vencido
    assert servicio.autorizar_sesion(computador.token_acceso)["sid"] == computador.sesion_id


def test_cerrar_en_todos_los_dispositivos():
    celular = iniciar(dispositivo="celular-123456")
    computador = iniciar(dispositivo="computador-99")
    assert servicio.cerrar(celular.usuario_id, celular.sesion_id, todas=True) == 2
    with pytest.raises(servicio.SesionInvalida):
        servicio.autorizar_sesion(computador.token_acceso)


def test_un_jwt_firmado_con_otra_llave_o_sin_firma_se_rechaza():
    inicio = iniciar()
    datos = tokens.verificar(inicio.token_acceso)
    sin_firma = jwt.encode(datos, None, algorithm="none")
    otra_llave = jwt.encode(datos, "otra-clave-cualquiera-de-32-bytes-o-mas", algorithm="HS256")
    for falso in (sin_firma, otra_llave):
        with pytest.raises(tokens.TokenInvalido):
            tokens.verificar(falso)


def test_purgar_vence_las_sesiones_sin_uso(monkeypatch):
    inicio = iniciar()
    monkeypatch.setenv("SESION_DIAS_RENOVACION", "0.01")
    from backend.sesiones import almacen

    with almacen.conexion() as con:
        con.execute("UPDATE sesiones SET renovacion_vence = '2000-01-01T00:00:00+00:00'")
    assert servicio.purgar() == 1
    with pytest.raises(servicio.SesionInvalida):
        servicio.autorizar_sesion(inicio.token_acceso)


# ---------------------------------------------------------------- delegación: actuar por la persona


def test_el_token_de_belo_del_login_se_reutiliza_sin_renovar(renovaciones):
    inicio = iniciar()
    servicio.token_belo(inicio.usuario_id)
    assert renovaciones == []


def test_cuando_vence_se_renueva_con_la_delegacion_y_se_guarda_la_rotada(renovaciones, monkeypatch):
    inicio = iniciar()
    monkeypatch.setattr(servicio, "_tokens_belo", {})                 # el token del login venció
    servicio.token_belo(inicio.usuario_id)
    monkeypatch.setattr(servicio, "_tokens_belo", {})
    servicio.token_belo(inicio.usuario_id)
    assert renovaciones == ["refresh-de-persona-a", "rotado-1"]        # la segunda usa la rotada


def test_si_belo_rechaza_la_delegacion_la_sesion_queda_revocada(monkeypatch):
    inicio = iniciar()
    monkeypatch.setattr(servicio, "_tokens_belo", {})

    def rechazar(refresh, client_id):
        raise belo_oauth.DelegacionRechazada("invalid_grant")

    monkeypatch.setattr(belo_oauth, "renovar", rechazar)
    with pytest.raises(servicio.SinDelegacion):
        servicio.token_belo(inicio.usuario_id)
    assert [s["estado"] for s in servicio.sesiones_de(inicio.usuario_id)] == ["revocada"]
    with pytest.raises(servicio.SesionInvalida):
        servicio.autorizar_sesion(inicio.token_acceso)


def test_los_vigias_atienden_a_quien_tiene_sesion_vigente(monkeypatch):
    monkeypatch.setenv("AUTH_MODO", "belo")
    a, b = iniciar("persona-a"), iniciar("persona-b")
    servicio.cerrar(b.usuario_id, b.sesion_id)
    assert servicio.usuarios_para_vigias() == [a.usuario_id]
    monkeypatch.setenv("AUTH_MODO", "demo")
    assert servicio.usuarios_para_vigias() == [None]


# ---------------------------------------------------------------- la API con login


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("AUTH_MODO", "belo")
    from backend.app import app

    return TestClient(app)


def _con(inicio: servicio.Inicio) -> dict:
    return {"Authorization": f"Bearer {inicio.token_acceso}"}


def test_sin_sesion_la_api_responde_401_y_salud_sigue_publica(api):
    assert api.get("/reglas").status_code == 401
    assert api.get("/reglas", headers={"Authorization": "Bearer basura"}).status_code == 401
    salud = api.get("/salud").json()
    assert salud["auth_modo"] == "belo" and salud["belo_auth_url"] == ISS


def test_por_la_api_cada_persona_ve_solo_sus_reglas(api):
    a, b = iniciar("persona-a"), iniciar("persona-b")
    reglas = api.get("/reglas", headers=_con(a)).json()
    reglas["pagos"]["limite_sin_aprobacion"]["monto"] = "777"
    assert api.put("/reglas", json=reglas, headers=_con(a)).status_code == 200

    def limite(inicio):
        return Decimal(api.get("/reglas", headers=_con(inicio)).json()["pagos"]["limite_sin_aprobacion"]["monto"])

    assert limite(a) == Decimal(777)
    assert limite(b) != Decimal(777)


def test_un_flujo_completo_de_agentes_queda_en_la_base_de_quien_lo_hizo(api, monkeypatch):
    """El grafo corre nodos en hilos propios: el usuario tiene que llegar hasta ellos. Un cobro de A
    genera sus operaciones, sus checkpoints y su bitácora; B no ve nada, y el modo demo tampoco."""
    for variable in ("MODELO_LLM", "LLM_USAR"):
        monkeypatch.delenv(variable, raising=False)                   # agentes con su respaldo, sin red
    a, b = iniciar("persona-a"), iniciar("persona-b")
    respuesta = api.post("/demo/ingreso", json={"monto": "1500.00", "moneda": "USD"}, headers=_con(a))
    assert respuesta.status_code == 200, respuesta.text
    thread_id = respuesta.json()["thread_id"]

    flujo = api.get(f"/flujos/{thread_id}", headers=_con(a))
    assert flujo.status_code == 200 and flujo.json()["operaciones"]
    assert api.get("/operaciones", headers=_con(a)).json()
    assert api.get("/operaciones", headers=_con(b)).json() == []
    assert api.get(f"/flujos/{thread_id}", headers=_con(b)).status_code == 404
    carpeta_a = config.ruta_datos_global() / "usuarios" / a.usuario_id
    assert (carpeta_a / "checkpoints.sqlite").exists() and (carpeta_a / "belo_estado.json").exists()
    from backend.core.operaciones import listar_operaciones

    assert listar_operaciones() == []                                 # la base del modo demo, intacta


def test_la_api_de_sesion_inicia_renueva_y_cierra(api):
    respuesta = api.post("/sesion", json={"belo_access_token": token_belo_falso("persona-a"),
                                          "belo_refresh_token": "refresh-de-persona-a", "client_id": "cliente-belo",
                                          "dispositivo_id": "navegador-abc123", "dispositivo": "Chrome"})
    assert respuesta.status_code == 200
    emitida = respuesta.json()
    cabecera = {"Authorization": f"Bearer {emitida['token_acceso']}"}
    yo = api.get("/sesion", headers=cabecera).json()
    assert yo["email"] == "persona-a@correo.test" and len(yo["sesiones"]) == 1
    renovada = api.post("/sesion/renovar", json={"token_renovacion": emitida["token_renovacion"]}).json()
    assert renovada["token_acceso"] != emitida["token_acceso"] or renovada["token_renovacion"] != emitida["token_renovacion"]
    assert api.delete("/sesion", headers={"Authorization": f"Bearer {renovada['token_acceso']}"}).json() == {"cerradas": 1}
    assert api.get("/reglas", headers={"Authorization": f"Bearer {renovada['token_acceso']}"}).status_code == 401


def test_si_belo_no_confirma_el_login_la_api_responde_401(api, monkeypatch):
    def rechazar(token):
        raise belo_oauth.TokenBeloInvalido("Belo rechazó el token")

    monkeypatch.setattr(belo_oauth, "confirmar", rechazar)
    respuesta = api.post("/sesion", json={"belo_access_token": token_belo_falso("persona-a"),
                                          "belo_refresh_token": "refresh-de-persona-a", "client_id": "cliente-belo",
                                          "dispositivo_id": "navegador-abc123"})
    assert respuesta.status_code == 401


def test_en_modo_demo_no_hay_login(monkeypatch):
    monkeypatch.setenv("AUTH_MODO", "demo")
    from backend.app import app

    cliente = TestClient(app)
    assert cliente.get("/reglas").status_code == 200
    assert cliente.post("/sesion", json={}).status_code in (409, 422)
