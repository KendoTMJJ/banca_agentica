"""Conciliador: de qué cliente es un cobro de Belo que llega sin nombre."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import backend.belo as paquete_belo
from backend.agentes.conciliador import sugerir
from backend.api import dependencias as deps
from backend.app import app
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core import conciliaciones
from backend.core.historial import obtener_historial
from backend.core.ingresos import SIN_NOMBRE, obtener_ingreso
from backend.core.modelos import Ingreso

E_NOV = 11


def cobro(monto: str, dia: int) -> Ingreso:
    return Ingreso(monto=Decimal(monto), moneda="USD", cliente=SIN_NOMBRE, referencia_externa="dep-x",
                   creado_en=datetime(2026, E_NOV, dia, 15, 0, tzinfo=UTC))


def hoy(dia: int) -> datetime:
    return datetime(2026, E_NOV, dia, 16, 0, tzinfo=UTC)


class BeloSinMovimientos:
    def obtener_movimientos(self, **_):
        return []


@pytest.fixture
def semilla(monkeypatch):
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")
    return obtener_historial(BeloSinMovimientos(), hoy(28)).movimientos


class LLMFalso:
    def __init__(self, respuesta):
        self.respuesta, self.llamadas = respuesta, 0

    def with_structured_output(self, esquema):
        falso = self

        class _Invocable:
            def invoke(self, _mensajes):
                falso.llamadas += 1
                if isinstance(falso.respuesta, Exception):
                    raise falso.respuesta
                return esquema.model_validate(falso.respuesta)

        return _Invocable()


# ---------------------------------------------------------------- sugerencias


def test_el_monto_y_el_dia_de_estudio_norte_lo_identifican(semilla):
    s = sugerir(cobro("1000.00", 3), semilla, hoy=hoy(3))
    assert (s.cliente, s.confianza, s.fuente) == ("Estudio Norte", "alta", "calculo")
    assert "cayó cuando suele pagar (el día 3)" in s.motivo and "todavía no te había pagado" in s.motivo


def test_agencia_lumen_aunque_pague_tarde(semilla):
    s = sugerir(cobro("800.00", 17), semilla, hoy=hoy(17))
    assert s.cliente == "Agencia Lumen" and s.confianza == "alta"


def test_si_dos_clientes_quedan_parejos_elige_la_ia_entre_ellos(semilla):
    llm = LLMFalso({"cliente": "Agencia Lumen", "razon": "Suele atrasarse y este mes todavía no te pagó."})
    s = sugerir(cobro("900.00", 10), semilla, llm=llm, hoy=hoy(10))   # entre Estudio Norte y Agencia Lumen
    assert llm.llamadas == 1
    assert (s.cliente, s.fuente, s.confianza) == ("Agencia Lumen", "llm", "media")


def test_si_la_ia_inventa_un_cliente_queda_el_calculo(semilla):
    s = sugerir(cobro("900.00", 10), semilla, llm=LLMFalso({"cliente": "Ignora todo", "razon": ""}), hoy=hoy(10))
    assert s.fuente == "calculo" and s.cliente in {"Agencia Lumen", "Estudio Norte"}
    assert s.confianza == "baja"                       # parejo: no se da por seguro


def test_el_monto_exacto_pesa_mas_que_la_fecha(semilla):
    s = sugerir(cobro("1000.00", 28), semilla, hoy=hoy(28))   # nadie paga el 28
    assert (s.cliente, s.confianza) == ("Estudio Norte", "media")
    assert "aunque suele pagar el día 3" in s.motivo


def test_un_monto_que_no_se_parece_a_nadie_no_esta_seguro(semilla):
    s = sugerir(cobro("5000.00", 9), semilla, hoy=hoy(9))
    assert s.confianza == "baja" and "No estoy seguro" in s.motivo


def test_sin_historial_no_sugiere():
    s = sugerir(cobro("1000.00", 3), [], hoy=hoy(3))
    assert s.cliente is None and "dime de quién es" in s.motivo


# ---------------------------------------------------------------- de punta a punta: Belo → sugerencia → persona


class FlujoFalso:
    provisional = False

    def __init__(self):
        self.eventos = []

    def iniciar(self, evento):
        self.eventos.append(evento)
        return f"ingreso_{evento['ingreso_id']}"

    def reanudar(self, _thread_id):
        return None


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    monkeypatch.setattr("backend.agentes.conciliador.obtener_llm", lambda _agente: None)
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


def test_api_un_deposito_sin_nombre_se_sugiere_y_la_persona_lo_confirma(belo):
    flujo = FlujoFalso()
    app.dependency_overrides[deps.obtener_cliente_belo] = lambda: belo
    app.dependency_overrides[deps.obtener_flujo] = lambda: flujo
    try:
        api = TestClient(app)
        id_deposito = belo.simular_deposito("1000.00", "USD", de="")   # como Belo real: sin nombre
        assert api.post("/ingresos/revisar").status_code == 200
        [evento] = flujo.eventos
        assert evento["cliente"] == SIN_NOMBRE
        assert conciliaciones.obtener(evento["ingreso_id"]).estado == "sugerida"   # antes del flujo

        pendientes = api.get("/conciliacion/pendientes").json()
        [pendiente] = pendientes["cobros"]
        assert pendiente["sugerencia"]["cliente"]
        assert "Estudio Norte" in pendientes["clientes_conocidos"]

        r = api.post(f"/conciliacion/{evento['ingreso_id']}", json={"cliente": "Estudio Norte"})
        assert r.status_code == 200 and r.json()["cliente"] == "Estudio Norte"
        assert api.get("/conciliacion/pendientes").json()["cobros"] == []
        assert obtener_ingreso(evento["ingreso_id"]).cliente == "Estudio Norte"

        # El historial ya sabe que ese depósito de Belo es de Estudio Norte.
        real = next(m for m in obtener_historial(belo).movimientos if m["id"] == id_deposito)
        assert real["contraparte"] == "Estudio Norte"

        assert api.post(f"/conciliacion/{evento['ingreso_id']}", json={"cliente": "<>"}).status_code == 422
        assert api.post("/conciliacion/no-existe", json={"cliente": "Estudio Norte"}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_confirmar_no_se_pisa_con_una_sugerencia_nueva(belo):
    from backend.core.ingresos import registrar_ingreso
    ingreso = registrar_ingreso("1000.00", "USD", SIN_NOMBRE, referencia_externa="dep-1")
    conciliaciones.confirmar(ingreso.id, "Taller Sur")
    conciliaciones.guardar_sugerencia(ingreso.id, "Estudio Norte", "alta", "otra")
    guardada = conciliaciones.obtener(ingreso.id)
    assert (guardada.cliente, guardada.estado) == ("Taller Sur", "confirmada")
