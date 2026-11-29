"""Ingresos reales: cada depósito de Belo arranca el flujo una sola vez."""

import threading
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.api import dependencias as deps
from backend.api.ingresos import revisar_ingresos
from backend.app import app
from backend.core.ingresos import (
    obtener_ingreso,
    obtener_ingreso_por_referencia,
    registrar_ingreso,
)


def deposito(id_, monto="10.00", moneda="USD", estado="completada", tipo="deposito", **extra):
    return {"id": id_, "tipo": tipo, "estado": estado, "codigo_belo": "USDT", "moneda": moneda,
            "monto": monto, "fecha": "2026-11-28T10:00:00Z", "contraparte": "Estudio Norte",
            "entrante": tipo == "deposito", **extra}


class BeloReal:
    def __init__(self, movimientos):
        self.movimientos, self.pedidos = movimientos, []

    def obtener_movimientos(self, desde=None, tipo=None, limite=50):
        self.pedidos.append(desde)
        return self.movimientos


class Flujo:
    provisional = False

    def __init__(self):
        self.eventos = []

    def iniciar(self, evento):
        self.eventos.append(evento)
        return f"ingreso_{evento['ingreso_id']}"

    def reiniciar(self):
        return 0


def test_un_deposito_nuevo_se_registra_y_arranca_el_flujo():
    flujo = Flujo()
    resultado = revisar_ingresos(BeloReal([deposito("tx-1", "25.50")]), flujo)
    assert len(resultado.nuevos) == 1 and resultado.revisados == 1
    ingreso = obtener_ingreso(resultado.nuevos[0].ingreso_id)
    assert (ingreso.monto, ingreso.moneda.value, ingreso.referencia_externa) == (Decimal("25.50"), "USD", "tx-1")
    assert flujo.eventos[0]["monto"] == "25.50"


def test_revisar_dos_veces_no_duplica():
    flujo, belo = Flujo(), BeloReal([deposito("tx-1")])
    revisar_ingresos(belo, flujo)
    assert revisar_ingresos(belo, flujo).nuevos == [] and len(flujo.eventos) == 1


@pytest.mark.parametrize("mov", [
    deposito("tx-2", estado="procesando"), deposito("tx-3", tipo="conversion"),
    deposito("tx-4", tipo="transferencia"),
    deposito("", monto="5.00"),
])
def test_lo_que_no_es_un_deposito_acreditado_no_cuenta(mov):
    flujo = Flujo()
    assert revisar_ingresos(BeloReal([mov]), flujo).nuevos == [] and flujo.eventos == []


@pytest.mark.parametrize("mov", [deposito("tx-5", moneda="EUR"), deposito("tx-6", moneda=None),
                                 deposito("tx-7", monto="0.001")])
def test_entrantes_en_otra_moneda_o_sin_monto_se_ignoran(mov):
    assert revisar_ingresos(BeloReal([mov]), Flujo()).ignorados == 1


def test_un_monto_con_mas_decimales_se_reparte_sobre_los_centavos_y_lo_dice():
    resultado = revisar_ingresos(BeloReal([deposito("tx-8", "5.123456")]), Flujo())
    ingreso = obtener_ingreso(resultado.nuevos[0].ingreso_id)
    assert ingreso.monto == Decimal("5.12")
    assert "recibido 5.123456" in ingreso.descripcion and "5.12" in ingreso.descripcion


def test_el_nombre_de_quien_envia_se_limpia():
    resultado = revisar_ingresos(BeloReal([deposito("tx-9", contraparte="<script>Ana</script>\n x")]), Flujo())
    assert obtener_ingreso(resultado.nuevos[0].ingreso_id).cliente == "scriptAna/script x"


def test_se_procesan_del_mas_viejo_al_mas_nuevo():
    flujo = Flujo()
    revisar_ingresos(BeloReal([deposito("nuevo", "2.00"), deposito("viejo", "1.00")]), flujo)
    assert [e["monto"] for e in flujo.eventos] == ["1.00", "2.00"]


def test_dos_revisiones_a_la_vez_registran_el_deposito_una_sola_vez():
    flujo, barrera = Flujo(), threading.Barrier(4)

    def revisar():
        barrera.wait()
        revisar_ingresos(BeloReal([deposito("tx-10")]), flujo)

    hilos = [threading.Thread(target=revisar) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert obtener_ingreso_por_referencia("tx-10") is not None
    assert len({e["ingreso_id"] for e in flujo.eventos}) == 1


def test_registrar_el_mismo_deposito_devuelve_el_existente():
    a = registrar_ingreso("10.00", "USD", "x", referencia_externa="tx-11")
    b = registrar_ingreso("10.00", "USD", "x", referencia_externa="tx-11")
    assert a.id == b.id
    assert registrar_ingreso("10.00", "USD", "x").id != registrar_ingreso("10.00", "USD", "x").id   # sin referencia


def test_busca_con_margen_desde_el_ultimo_deposito(monkeypatch):
    monkeypatch.delenv("BELO_INGRESOS_DESDE", raising=False)
    belo = BeloReal([])
    revisar_ingresos(belo, Flujo())
    registrar_ingreso("10.00", "USD", "x", referencia_externa="tx-12")
    revisar_ingresos(belo, Flujo())
    assert belo.pedidos[0] < belo.pedidos[1]          # ahora busca desde el último depósito (menos un día)
    monkeypatch.setenv("BELO_INGRESOS_DESDE", "2026-01-01T00:00:00Z")
    revisar_ingresos(belo, Flujo())
    assert belo.pedidos[-1] == "2026-01-01T00:00:00Z"


# ---------------------------------------------------------------- por la API


OBTENER_BELO = deps.obtener_cliente_belo
OBTENER_FLUJO = deps.obtener_flujo


@pytest.fixture
def api(monkeypatch):
    belo, flujo = BeloReal([deposito("tx-20", "30.00")]), Flujo()
    monkeypatch.setattr(deps, "obtener_cliente_belo", lambda: belo)
    monkeypatch.setenv("BELO_REVISAR_INGRESOS_SEGUNDOS", "0")
    app.dependency_overrides[OBTENER_BELO] = lambda: belo
    app.dependency_overrides[OBTENER_FLUJO] = lambda: flujo
    with TestClient(app) as cliente:
        yield cliente, belo, flujo
    app.dependency_overrides.clear()


def test_revisar_ingresos_por_la_api(api):
    cliente, _, flujo = api
    r = cliente.post("/ingresos/revisar")
    assert r.status_code == 200 and len(r.json()["nuevos"]) == 1 and len(flujo.eventos) == 1
    assert cliente.post("/ingresos/revisar").json()["nuevos"] == []


def test_con_belo_real_no_hay_ingreso_simulado_y_reiniciar_no_toca_saldos(api):
    cliente, _, _ = api
    r = cliente.post("/demo/ingreso", json={"cliente": "x", "monto": "10.00"})
    assert r.status_code == 501 and "/ingresos/revisar" in r.json()["detail"]
    assert cliente.post("/demo/reiniciar").json()["saldos_reiniciados"] is False


def test_sin_lectura_de_movimientos_da_501(api):
    cliente, _, _ = api
    app.dependency_overrides[OBTENER_BELO] = lambda: object()
    assert cliente.post("/ingresos/revisar").status_code == 501


# ---------------------------------------------------------------- con el simulador (mismo camino que Belo real)


@pytest.fixture
def con_simulador(tmp_path, monkeypatch):
    from backend.belo import simulado
    from backend.belo.cotizaciones import fuente_cotizaciones

    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    monkeypatch.setenv("BELO_REVISAR_INGRESOS_SEGUNDOS", "0")
    belo, flujo = simulado.ClienteBeloSimulado(), Flujo()
    belo.reiniciar_demo()
    monkeypatch.setattr(deps, "obtener_cliente_belo", lambda: belo)
    app.dependency_overrides[OBTENER_BELO] = lambda: belo
    app.dependency_overrides[OBTENER_FLUJO] = lambda: flujo
    with TestClient(app) as cliente:
        yield cliente, belo, flujo
    app.dependency_overrides.clear()


def test_el_ingreso_de_la_demo_pasa_por_la_deteccion_de_depositos(con_simulador):
    cliente, belo, _ = con_simulador
    r = cliente.post("/demo/ingreso", json={"cliente": "Estudio Norte", "monto": "1000.00"})
    assert r.status_code == 200
    ingreso = obtener_ingreso(r.json()["ingreso_id"])
    assert ingreso.referencia_externa == belo.obtener_movimientos()[0]["id"]
    assert cliente.post("/ingresos/revisar").json()["nuevos"] == []        # no se registra dos veces
    assert cliente.post("/demo/ingreso", json={"cliente": "x", "monto": "10", "moneda": "BTC"}).status_code == 422


def test_la_persona_aprueba_en_belo_y_mueve_a_la_alcancia(con_simulador):
    cliente, belo, _ = con_simulador
    belo.simular_deposito("1000.00")
    c = belo.cotizar_conversion("USD", "ARS", "100.00")
    belo.confirmar_operacion(c["id"], "conversion")
    r = cliente.post(f"/demo/belo/aprobar/{c['id']}", json={"aprobar": True})
    assert r.status_code == 200 and r.json()["aprobacion"] == "aprobada"
    assert cliente.post(f"/demo/belo/aprobar/{c['id']}", json={"aprobar": True}).status_code == 409
    impuestos = next(a for a in belo.obtener_alcancias() if a["nombre"] == "Impuestos")
    r = cliente.post("/demo/belo/alcancia", json={"alcancia_id": impuestos["id"], "monto": "200.00"})
    assert r.status_code == 200 and r.json()["saldo"] == "200.00"
    assert cliente.post("/demo/belo/alcancia", json={"alcancia_id": "99", "monto": "1.00"}).status_code == 400


def test_con_belo_real_los_disparadores_de_la_persona_dan_501(api):
    cliente, _, _ = api
    assert cliente.post("/demo/belo/aprobar/tx-1", json={"aprobar": True}).status_code == 501
    assert cliente.post("/demo/belo/alcancia", json={"alcancia_id": "1", "monto": "1.00"}).status_code == 501
