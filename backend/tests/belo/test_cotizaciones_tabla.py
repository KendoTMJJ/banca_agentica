"""Sección "Cotizaciones": cada activo en la moneda local, con "Vendes a" y "Compras a"."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.api import dependencias as deps
from backend.api.consultas import moneda_de_la_cuenta
from backend.app import app
from backend.belo import cotizaciones as modulo
from backend.belo.cotizaciones import FuenteCotizaciones, cotizaciones_en, precio_en
from backend.core.reglas import guardar_reglas, obtener_reglas

TABLA = [
    {"pairCode": "USDT/COLt", "bid": "3441.24", "ask": "3519.5355"},
    {"pairCode": "USDC/COLt", "bid": "3438.449", "ask": "3527.28"},
    {"pairCode": "COLt/ARGt", "bid": "0.4925", "ask": "0.5080"},   # solo el inverso
    {"pairCode": "BTC/COLt", "bid": "1", "ask": "2"},              # no se muestra
]


@pytest.fixture
def fuente(monkeypatch):
    monkeypatch.delenv("BELO_COTIZACION_OFFLINE", raising=False)
    return FuenteCotizaciones(consultar=lambda: TABLA)


def test_vendes_y_compras_en_pesos_colombianos(fuente):
    datos = cotizaciones_en("COP", fuente)
    assert (datos["token"], datos["fuente"]) == ("COLt", "api")
    filas = {f["activo"]: f for f in datos["cotizaciones"]}
    assert list(filas) == ["USDT", "USDC", "ARGt"]                 # el orden de la app, sin BTC
    assert (filas["USDT"]["vendes"], filas["USDT"]["compras"]) == ("3441.24", "3519.54")
    assert filas["USDT"]["diferencia_pct"] == "2.28"


def test_el_par_invertido_se_da_vuelta_bien():
    tabla = {f["pairCode"]: f for f in TABLA}
    vendes, compras = precio_en(tabla, "ARGt", "COLt")
    assert vendes == Decimal(1) / Decimal("0.5080") and compras == Decimal(1) / Decimal("0.4925")
    assert vendes < compras


def test_sin_belo_queda_el_dolar_de_respaldo(monkeypatch):
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    datos = cotizaciones_en("ARS", FuenteCotizaciones(consultar=lambda: TABLA))
    assert datos["fuente"] == "respaldo"
    assert [f["activo"] for f in datos["cotizaciones"]] == ["USDT"] and datos["cotizaciones"][0]["compras"] is None


def test_moneda_no_soportada():
    with pytest.raises(ValueError):
        cotizaciones_en("USD")


# ---------------------------------------------------------------- de qué moneda mostrar


class BeloConSaldos:
    def __init__(self, saldos):
        self.saldos = saldos

    def obtener_saldos(self):
        return self.saldos


def saldo(moneda, disponible):
    return {"cuenta": f"cuenta_{moneda.lower()}", "moneda": moneda, "disponible": disponible}


def test_sin_mandato_se_usa_la_moneda_local_con_mas_saldo():
    belo = BeloConSaldos([saldo("USD", "150.00"), saldo("ARS", "0.00"), saldo("COP", "9096.00")])
    assert moneda_de_la_cuenta(belo).value == "COP"


def test_con_mandato_manda_su_moneda_local():
    guardar_reglas(obtener_reglas())   # el mandato por defecto, en ARS, ya guardado
    belo = BeloConSaldos([saldo("COP", "9096.00")])
    assert moneda_de_la_cuenta(belo).value == "ARS"


def test_api_cotizaciones(monkeypatch, fuente):
    monkeypatch.setattr(modulo, "fuente_cotizaciones", fuente)
    app.dependency_overrides[deps.obtener_cliente_belo] = lambda: BeloConSaldos([saldo("COP", "9096.00")])
    try:
        cliente = TestClient(app)
        r = cliente.get("/cotizaciones")
        assert r.status_code == 200 and r.json()["moneda_local"] == "COP"
        assert cliente.get("/cotizaciones", params={"moneda": "USD"}).status_code == 422
    finally:
        app.dependency_overrides.clear()
