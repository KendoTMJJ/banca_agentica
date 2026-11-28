"""Simulador de mandatos, consultor de preguntas y diagnóstico de errores (con LLM falso)."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

import backend.belo as paquete_belo
from backend.agentes.consultor import hechos_del_periodo, responder
from backend.agentes.diagnostico import diagnosticar
from backend.agentes.ejecutor import ejecutar_aprobadas
from backend.agentes.simulador_mandato import simular_mandato
from backend.api import dependencias as deps
from backend.app import app
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core.modelos import Reglas
from backend.core.operaciones import obtener_operacion
from backend.core.verificacion import verificar_una


class LLMFalso:
    def __init__(self, **respuestas):
        self.respuestas, self.mensajes = respuestas, []

    def with_structured_output(self, esquema):
        falso = self

        class _Invocable:
            def invoke(self, mensajes):
                falso.mensajes.append(mensajes)
                respuesta = falso.respuestas[esquema.__name__]
                if isinstance(respuesta, Exception):
                    raise respuesta
                return esquema.model_validate(respuesta)

        return _Invocable()


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setenv("PERMITIR_COTIZACION_RESPALDO", "true")
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


# ---------------------------------------------------------------- simulador de mandatos


def test_simula_cuatro_meses_con_el_historial(belo):
    s = simular_mandato(Reglas(), belo, llm=None)
    assert s.base == "historial"
    assert [e.escenario for e in s.escenarios] == ["normal", "menos_ingresos", "gasto_extra", "cobro_atrasado"]
    normal, menos = s.escenarios[0], s.escenarios[1]
    assert normal.alcanza and normal.ingresos_usd > menos.ingresos_usd
    assert "Estudio Norte" in menos.titulo                    # falta el cliente que más paga
    assert "alquiler" in normal.gastos_que_piden_aprobacion   # supera el límite sin aprobación
    assert s.fuente_explicacion == "plantilla" and s.sugerencias


def test_un_borrador_mas_exigente_no_aguanta(belo):
    reglas = Reglas.model_validate({**Reglas().model_dump(), "ingresos": {
        **Reglas().ingresos.model_dump(), "porcentaje_impuestos": Decimal(80)}})
    s = simular_mandato(reglas, belo, llm=None)
    assert any(not e.alcanza for e in s.escenarios)
    assert "te faltarían" in s.explicacion


def test_la_explicacion_de_la_ia_con_cifras_inventadas_se_descarta(belo):
    inventa = LLMFalso(SimulacionLLM={"explicacion": "Te sobran 99999 USD.", "sugerencias": []})
    assert simular_mandato(Reglas(), belo, llm=inventa).fuente_explicacion == "plantilla"
    buena = LLMFalso(SimulacionLLM={"explicacion": "Aguantas casi todo; el riesgo es que falte tu mejor cliente.",
                                    "sugerencias": ["Sube tu colchón."]})
    s = simular_mandato(Reglas(), belo, llm=buena)
    assert s.fuente_explicacion == "llm" and s.sugerencias == ["Sube tu colchón."]


# ---------------------------------------------------------------- consultor


def test_los_hechos_comparan_meses_con_el_ahorro(belo):
    hechos = hechos_del_periodo(belo)
    meses = hechos["meses"]
    assert len(meses) >= 3
    pasado = next(m for m in meses if m["ahorro_usd"] == "420.00")    # el mes anterior de la semilla
    assert Decimal(pasado["cobros_usd"]) > 0


def test_responde_con_la_ia_si_sus_cifras_estan_en_los_hechos(belo):
    hechos = hechos_del_periodo(belo)
    anterior = next(m for m in hechos["meses"] if m["ahorro_usd"] == "420.00")
    llm = LLMFalso(RespuestaLLM={"respuesta": f"El mes pasado ahorraste {anterior['ahorro_usd']} USD."})
    r = responder("¿Por qué ahorré menos?", belo, llm)
    assert r.fuente == "llm" and "420.00" in r.respuesta
    assert "<pregunta>" in llm.mensajes[0][1].content


def test_si_la_ia_inventa_una_cifra_responde_la_plantilla(belo):
    r = responder("¿Por qué ahorré menos?", belo, LLMFalso(RespuestaLLM={"respuesta": "Ahorraste 12345 USD."}))
    assert r.fuente == "plantilla" and "ahorrad" in r.respuesta


# ---------------------------------------------------------------- diagnóstico


def test_diagnostico_de_una_conversion_rechazada_no_promete_reintentos(belo, crear_operacion, decidir):
    op = crear_operacion(tipo="conversion", monto=Decimal("100.00"), moneda="USD", moneda_destino="ARS",
                         origen="cuenta_usd", destino="cuenta_ars", ingreso_id="ing-1", motivo="convierto")
    decidir(op.id, "auto")
    ejecutar_aprobadas([op.id], belo)
    belo.simular_aprobacion(obtener_operacion(op.id).resultado["id_belo"], aprobar=False)
    d = diagnosticar(verificar_una(op.id, belo))
    assert d.categoria == "rechazada_por_ti" and d.se_movio_dinero == "no"
    assert not any("vuelve a proponer" in o for o in d.opciones)


def test_diagnostico_de_un_pago_sin_saldo(belo, crear_operacion, decidir):
    op = crear_operacion(tipo="pago", agente="pagos", monto=Decimal("9.99"), moneda="USD", origen="cuenta_usd",
                         destino="comercio:streaming_plus", motivo="pago")
    decidir(op.id, "auto")
    ejecutar_aprobadas([op.id], belo)
    belo._estado["cuentas"]["USD"] = "0.00"
    belo.simular_aprobacion(obtener_operacion(op.id).resultado["id_belo"])
    d = diagnosticar(verificar_una(op.id, belo))
    assert d.categoria == "sin_saldo" and any("vuelve a proponer" in o for o in d.opciones)


def test_lo_que_salio_bien_no_tiene_diagnostico(crear_operacion):
    assert diagnosticar(crear_operacion()) is None


# ---------------------------------------------------------------- API


def test_api_simular_preguntar_y_diagnosticar(belo, monkeypatch):
    for modulo in ("simulador_mandato", "consultor"):
        monkeypatch.setattr(f"backend.agentes.{modulo}.obtener_llm", lambda _agente: None)
    app.dependency_overrides[deps.obtener_cliente_belo] = lambda: belo
    try:
        cliente = TestClient(app)
        r = cliente.post("/mandato/simular")
        assert r.status_code == 200 and len(r.json()["escenarios"]) == 4 and r.json()["id"]
        r = cliente.post("/preguntas", json={"pregunta": "¿Por qué ahorré menos?"})
        assert r.status_code == 200 and r.json()["respuesta"]
        assert len(cliente.get("/preguntas").json()) == 1
        assert cliente.get("/diagnostico/no-existe").status_code == 404
    finally:
        app.dependency_overrides.clear()
