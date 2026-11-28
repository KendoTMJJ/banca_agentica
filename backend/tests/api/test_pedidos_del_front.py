"""Lo que el frontend pidió al backend (sus TODOs): cobros, repartos, contexto, mandato, facturas, precio."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import backend.belo as paquete_belo
from backend.agentes import grafo as modulo_grafo
from backend.agentes.facturas import FacturaEntrada
from backend.agentes.reparto import contexto_del_mes
from backend.api import dependencias as deps
from backend.app import app
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core import conciliaciones
from backend.core.ejecucion import con_precio
from backend.core.historial import obtener_historial, panorama_del_mes
from backend.core.ingresos import SIN_NOMBRE, registrar_ingreso
from backend.core.modelos import Reglas, ReglasPagos
from backend.core.reglas import guardar_reglas


class FlujoDePrueba:
    """Como FlujoGrafo, pero con un grafo en memoria."""

    provisional = False

    def __init__(self):
        self.grafo = modulo_grafo.construir_grafo(InMemorySaver(), usar_llm_del_entorno=False)

    def iniciar(self, evento):
        return modulo_grafo.iniciar_flujo(evento, self.grafo)

    def reanudar(self, thread_id):
        modulo_grafo.reanudar_flujo(thread_id, self.grafo)

    def estado(self, thread_id):
        return modulo_grafo.estado_flujo(thread_id, self.grafo)

    def responder_reparto(self, thread_id, pedido):
        modulo_grafo.responder_reparto(thread_id, pedido, self.grafo)


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setenv("PERMITIR_COTIZACION_RESPALDO", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


@pytest.fixture
def api(belo):
    flujo = FlujoDePrueba()
    app.dependency_overrides[deps.obtener_cliente_belo] = lambda: belo
    app.dependency_overrides[deps.obtener_flujo] = lambda: flujo
    yield TestClient(app), flujo
    app.dependency_overrides.clear()


# ---------------------------------------------------------------- GET /ingresos


def test_ingresos_con_su_flujo_y_su_conciliacion(api):
    cliente, _ = api
    demo = registrar_ingreso("500.00", "USD", "Estudio Norte")
    belo_real = registrar_ingreso("1000.00", "USD", SIN_NOMBRE, referencia_externa="dep-1")
    conciliaciones.guardar_sugerencia(belo_real.id, "Estudio Norte", "alta", "coincide")

    lista = cliente.get("/ingresos").json()
    assert [i["ingreso"]["id"] for i in lista] == [belo_real.id, demo.id]
    uno = cliente.get(f"/ingresos/{belo_real.id}").json()
    assert uno["thread_id"] == f"ingreso_{belo_real.id}" and uno["desde_belo"] is True
    assert uno["conciliacion"] == {"cliente": "Estudio Norte", "estado": "sugerida", "confianza": "alta"}
    assert cliente.get(f"/ingresos/{demo.id}").json()["conciliacion"] is None
    assert cliente.get("/ingresos/no-existe").status_code == 404


# ---------------------------------------------------------------- repartos: esperando y respondidos


def test_flujos_esperando_el_reparto_y_lo_que_respondio_la_persona(api, belo):
    cliente, flujo = api
    guardar_reglas(Reglas(pagos=ReglasPagos(comercios_permitidos=[], gastos_fijos=[])))   # directo al reparto
    belo.simular_deposito("1000.00")
    ingreso = registrar_ingreso("1000.00", "USD", "Estudio Norte")
    hilo = flujo.iniciar({"tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente,
                          "monto": "1000.00", "moneda": "USD"})

    esperando = cliente.get("/flujos/esperando", params={"fase": "reparto"}).json()
    assert [f["thread_id"] for f in esperando] == [hilo] and esperando[0]["reparto"]["sobrante"]
    assert cliente.get("/flujos/esperando", params={"fase": "pagos"}).json() == []

    r = cliente.post(f"/flujos/{hilo}/reparto", json={"accion": "ajustar", "porcentaje_ahorro": "40"})
    assert r.status_code == 200
    [respondido] = cliente.get("/flujos/repartos-respondidos").json()
    assert (respondido["thread_id"], respondido["accion"], respondido["porcentaje_ahorro"]) == (hilo, "ajustar", "40")
    assert respondido["propuesta"]["sobrante"] == esperando[0]["reparto"]["sobrante"]
    assert respondido["fecha"]


# ---------------------------------------------------------------- contexto, simulación, mandato


def test_el_contexto_del_reparto_trae_lo_pagado_por_fuera(monkeypatch):
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")

    class SinMovimientos:
        def obtener_movimientos(self, **_):
            return []

    panorama = panorama_del_mes(obtener_historial(SinMovimientos()).movimientos, Reglas())
    assert contexto_del_mes(panorama)["gastos_pagados_por_fuera"] == [{"comercio": "gimnasio", "dia": 1}]
    assert panorama["meses_con_cobros"] == 3


def test_la_simulacion_dice_cuantos_meses_uso_y_el_mandato_si_esta_configurado(api, monkeypatch):
    cliente, _ = api
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")
    monkeypatch.setattr("backend.agentes.simulador_mandato.obtener_llm", lambda _agente: None)
    simulacion = cliente.post("/mandato/simular").json()
    assert (simulacion["base"], simulacion["meses_de_historial"]) == ("historial", 3)

    assert cliente.get("/reglas/estado").json() == {"configurado": False}
    assert cliente.put("/reglas", json=cliente.get("/reglas").json()).status_code == 200
    assert cliente.get("/reglas/estado").json() == {"configurado": True}


# ---------------------------------------------------------------- factura y precio


def test_la_factura_guarda_solo_el_nombre_del_archivo():
    entrada = FacturaEntrada(comercio="internet", monto="25000.00",
                             nombre_archivo="C:\\Users\\alguien\\Descargas\\factura <nov>.pdf")
    assert entrada.nombre_archivo == "factura nov.pdf"
    assert FacturaEntrada(comercio="internet", monto="1.00", nombre_archivo="../../x/").nombre_archivo is None


def test_el_precio_se_calcula_si_belo_no_lo_devuelve():
    calculado = con_precio({"monto": "100.00", "monto_destino": "115000.00"})
    assert calculado["precio"] == "1150.0000" and calculado["precio_calculado"] is True
    assert con_precio({"monto": "100", "monto_destino": "1", "precio": "9"})["precio"] == "9"   # el de Belo manda
    assert "precio" not in con_precio({"monto": "100"})


def test_al_completar_la_conversion_queda_la_tasa(belo, crear_operacion, decidir):
    from backend.agentes.ejecutor import ejecutar_aprobadas
    from backend.core.operaciones import obtener_operacion
    from backend.core.verificacion import verificar_una

    op = crear_operacion(tipo="conversion", monto=Decimal("100.00"), moneda="USD", moneda_destino="ARS",
                         origen="cuenta_usd", destino="cuenta_ars", ingreso_id="ing-1", motivo="convierto")
    decidir(op.id, "auto")
    ejecutar_aprobadas([op.id], belo)
    belo.simular_aprobacion(obtener_operacion(op.id).resultado["id_belo"])
    final = verificar_una(op.id, belo)
    assert Decimal(final.resultado["cotizacion"]["precio"]) > 0
    assert final.resultado["cotizacion"]["monto_destino"] == final.resultado["monto_recibido"]
