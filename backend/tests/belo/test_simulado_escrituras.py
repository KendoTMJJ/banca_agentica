"""Escrituras del simulador: cada una mueve dinero una sola vez por clave, como un proveedor real."""

import json
import threading
from decimal import Decimal

import pytest

from backend.belo import ErrorBeloNoDisponible, simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")       # tasa de respaldo: 1150 ARS por USD
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    cliente.simular_ingreso("Estudio Norte", "1000.00", "USD")   # cuenta_usd = 1150.00
    return cliente


def saldo(cliente, cuenta):
    return next((Decimal(s["disponible"]) for s in cliente.obtener_saldos() if s["cuenta"] == cuenta), None)


# ---------------------------------------------------------------- cada escritura


def test_mover_a_rendimiento_es_uno_a_uno(belo):
    r = belo.mover_a_rendimiento("100.00", "USD", "ahorro_1")
    assert r["ok"] and r["referencia_externa"] == "belo_ahorro_1"
    assert saldo(belo, "cuenta_usd") == Decimal("1050.00") and saldo(belo, "rendimiento_usdc") == Decimal("600.00")


def test_convertir_moneda_usa_la_cotizacion_y_redondea_hacia_abajo(belo):
    r = belo.convertir_moneda("USD", "ARS", "282.61", "conversion_1")
    assert r["ok"] and r["tasa"] == "1150.00" and r["monto_recibido"] == "325001.50" and r["fuente"] == "respaldo"
    assert saldo(belo, "cuenta_usd") == Decimal("867.39") and saldo(belo, "cuenta_ars") == Decimal("405001.50")
    assert belo.convertir_moneda("USD", "ARS", "0.01", "conversion_2")["monto_recibido"] == "11.50"


def test_convertir_a_una_moneda_nueva_crea_su_cuenta(belo):
    r = belo.convertir_moneda("USD", "COP", "10.00", "conversion_cop")
    assert r["ok"] and saldo(belo, "cuenta_cop") == Decimal(r["monto_recibido"]) > 0


@pytest.mark.parametrize(("de", "a"), [("ARS", "USD"), ("USD", "USD"), ("USD", "USDC"), ("USD", "XYZ")])
def test_conversiones_no_soportadas(belo, de, a):
    assert belo.convertir_moneda(de, a, "10.00", "c") == {"ok": False, "error": "parametro_invalido"}
    assert saldo(belo, "cuenta_usd") == Decimal("1150.00")


def test_enviar_pago_descuenta_y_registra(belo):
    r = belo.enviar_pago("comercio:alquiler", "350000.00", "ARS", "Alquiler de noviembre", "pago_1")
    assert r == {"ok": False, "error": "saldo_insuficiente"}                 # solo hay 80000 ARS
    assert belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_2")["ok"]
    assert saldo(belo, "cuenta_usd") == Decimal("1127.01")
    assert [p["destino"] for p in belo._estado["pagos"]] == ["comercio:adobe"]


@pytest.mark.parametrize(("destino", "moneda"), [("comercio:x", "USDC"), ("comercio:x", "COP"), ("", "USD")])
def test_pago_sin_cuenta_o_sin_destino(belo, destino, moneda):
    assert belo.enviar_pago(destino, "5.00", moneda, "", "p") == {"ok": False, "error": "parametro_invalido"}


def test_congelar_tarjeta(belo):
    assert belo.congelar_tarjeta("tj_01", "cobro raro", "congelar_1") == {
        "ok": True, "referencia_externa": "belo_congelar_1", "ya_estaba_congelada": False}
    assert belo._estado["tarjetas"]["tj_01"]["estado"] == "congelada"
    assert belo.congelar_tarjeta("tj_01", "otro", "congelar_2")["ya_estaba_congelada"] is True
    assert belo.congelar_tarjeta("tj_99", "x", "congelar_3") == {"ok": False, "error": "parametro_invalido"}


@pytest.mark.parametrize("monto", ["-5", "0", "1.001", "NaN", "1e50", "abc"])
def test_montos_invalidos_no_mueven_nada(belo, monto):
    for r in (belo.mover_a_rendimiento(monto, "USD", "k1"), belo.convertir_moneda("USD", "ARS", monto, "k2"),
              belo.enviar_pago("comercio:x", monto, "USD", "", "k3")):
        assert r == {"ok": False, "error": "parametro_invalido"}
    assert saldo(belo, "cuenta_usd") == Decimal("1150.00")


# ---------------------------------------------------------------- idempotencia


@pytest.mark.parametrize("llamar", [
    lambda b, m: b.mover_a_rendimiento(m, "USD", "clave"),
    lambda b, m: b.convertir_moneda("USD", "ARS", m, "clave"),
    lambda b, m: b.enviar_pago("comercio:adobe", m, "USD", "x", "clave"),
])
def test_misma_clave_mismo_resultado_y_otra_cosa_es_clave_reutilizada(belo, llamar):
    primero = llamar(belo, "10.00")
    despues = saldo(belo, "cuenta_usd")
    assert llamar(belo, "10.00") == primero
    assert llamar(belo, "10") == primero          # mismo monto escrito distinto: misma huella
    assert saldo(belo, "cuenta_usd") == despues == Decimal("1140.00")
    assert llamar(belo, "11.00") == {"ok": False, "error": "clave_reutilizada"}


def test_una_misma_clave_en_paralelo_mueve_dinero_una_sola_vez(belo):
    barrera = threading.Barrier(8)

    def pagar():
        barrera.wait()
        belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_unico")

    hilos = [threading.Thread(target=pagar) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert saldo(belo, "cuenta_usd") == Decimal("1127.01") and len(belo._estado["pagos"]) == 1


def test_un_error_de_negocio_no_queda_guardado(belo):
    assert belo.enviar_pago("comercio:alquiler", "350000.00", "ARS", "", "pago_a")["error"] == "saldo_insuficiente"
    belo.convertir_moneda("USD", "ARS", "300.00", "conversion_a")
    assert belo.enviar_pago("comercio:alquiler", "350000.00", "ARS", "", "pago_a")["ok"]   # ahora alcanza


def test_lo_ejecutado_sobrevive_a_un_reinicio_del_proceso(belo):
    r = belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_1")
    otro = ClienteBeloSimulado()                                   # relee belo_estado.json
    assert otro.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_1") == r
    assert saldo(otro, "cuenta_usd") == Decimal("1127.01")
    assert json.loads(simulado.ESTADO.read_text("utf-8"))["ejecuciones"]["pago_1"]["resultado"] == r


# ---------------------------------------------------------------- reconciliación y fallas


def test_consultar_operacion(belo):
    assert belo.consultar_operacion("pago_1") == {"encontrada": False}
    r = belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_1")
    assert belo.consultar_operacion("pago_1") == {"encontrada": True, "estado": "completada", "resultado": r}


def test_caida_antes_no_procesa_nada(belo):
    belo.configurar_fallas("caida_antes")
    with pytest.raises(ErrorBeloNoDisponible):
        belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_1")
    assert belo.consultar_operacion("pago_1") == {"encontrada": False}
    assert saldo(belo, "cuenta_usd") == Decimal("1150.00")
    assert belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_2")["ok"]   # la falla se usó una vez


def test_timeout_despues_procesa_y_la_reconciliacion_lo_encuentra(belo):
    belo.configurar_fallas("timeout_despues")
    with pytest.raises(ErrorBeloNoDisponible):
        belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_1")
    assert belo.consultar_operacion("pago_1")["encontrada"] is True
    assert saldo(belo, "cuenta_usd") == Decimal("1127.01")


def test_modo_de_falla_desconocido(belo):
    with pytest.raises(ValueError):
        belo.configurar_fallas("explotar")


def test_reiniciar_demo_borra_ejecuciones_pagos_y_tarjetas(belo):
    belo.enviar_pago("comercio:adobe", "22.99", "USD", "Adobe", "pago_1")
    belo.congelar_tarjeta("tj_01", "x", "c1")
    belo.configurar_fallas("caida_antes")
    belo.reiniciar_demo()
    assert belo._estado["ejecuciones"] == {} and belo._estado["pagos"] == []
    assert belo._estado["tarjetas"]["tj_01"]["estado"] == "activa"
    assert belo.enviar_pago("comercio:x", "1.00", "USD", "", "pago_1")["ok"]          # la falla se limpió
