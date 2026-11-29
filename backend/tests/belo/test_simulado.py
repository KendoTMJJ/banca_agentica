"""Simulador de Belo: la misma interfaz y los mismos límites que el MCP real (belo/cliente.py)."""

import json
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

import backend.belo as belo_pkg
from backend.belo import ErrorBeloNoDisponible, ErrorBeloRechazo, simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado


class Reloj:
    def __init__(self):
        self.ahora = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.ahora

    def avanzar(self, minutos):
        self.ahora += timedelta(minutes=minutos)


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def belo(tmp_path, monkeypatch, reloj):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")       # tasa de respaldo: 1150 ARS por USD
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado(reloj=reloj)
    cliente.reiniciar_demo()
    return cliente


def saldo(cliente, moneda):
    return next(Decimal(s["disponible"]) for s in cliente.obtener_saldos() if s["moneda"] == moneda)


def alcancia(cliente, nombre):
    return next(a for a in cliente.obtener_alcancias() if a["nombre"] == nombre)


# ---------------------------------------------------------------- lecturas (como Belo real)


def test_saldos_rendimientos_y_alcancias_de_la_semilla(belo):
    saldos = {s["moneda"]: (s["cuenta"], s["disponible"]) for s in belo.obtener_saldos()}
    assert saldos["USD"] == ("cuenta_usd", "150.00") and saldos["ARS"] == ("cuenta_ars", "80000.00")
    assert set(saldos) == {"USD", "USDC", "ARS", "BRL", "MXN", "CLP", "COP", "BOB", "PEN"}
    assert belo.obtener_rendimientos()["ARS"] == "35.00%"
    assert {a["nombre"] for a in belo.obtener_alcancias()} == {"Impuestos", "Ahorro", "Viaje", "Inversión"}
    assert belo.obtener_alcancias("ARS") == []


def test_lo_que_belo_real_no_permite_no_existe(belo):
    for metodo in ("mover_entre_cuentas", "mover_a_rendimiento", "convertir_moneda", "enviar_pago",
                   "congelar_tarjeta", "simular_ingreso"):
        assert not hasattr(belo, metodo), metodo


# ---------------------------------------------------------------- depósitos (ingresos)


def test_un_deposito_aparece_en_los_movimientos(belo):
    id_ = belo.simular_deposito("1000.00", "USD", "Estudio Norte")
    mov = belo.obtener_movimientos()[0]
    assert (mov["id"], mov["tipo"], mov["estado"], mov["entrante"], mov["contraparte"]) == (
        id_, "deposito", "completada", True, "Estudio Norte")
    assert saldo(belo, "USD") == Decimal("1150.00")


@pytest.mark.parametrize(("monto", "moneda"), [("-10", "USD"), ("0", "USD"), ("1.001", "USD"), ("10", "XYZ")])
def test_deposito_invalido(belo, monto, moneda):
    with pytest.raises(ValueError):
        belo.simular_deposito(monto, moneda)


def test_movimientos_filtrados_por_fecha_y_tipo(belo, reloj):
    belo.simular_deposito("10.00")
    reloj.avanzar(60)
    belo.simular_deposito("20.00")
    desde = (reloj.ahora - timedelta(minutes=1)).isoformat()
    assert [m["monto"] for m in belo.obtener_movimientos(desde=desde)] == ["20.00"]
    assert belo.obtener_movimientos(tipo="conversion") == []


# ---------------------------------------------------------------- conversión en dos pasos


def test_conversion_cotizar_confirmar_y_aprobar(belo):
    belo.simular_deposito("1000.00")
    cotizada = belo.cotizar_conversion("USD", "ARS", "282.61")
    assert (cotizada["estado"], cotizada["precio"], cotizada["monto_destino"]) == ("cotizada", "1150.00", "325001.50")
    assert saldo(belo, "USD") == Decimal("1150.00")                    # cotizar no mueve nada
    assert belo.obtener_movimientos(tipo="conversion") == []          # una cotización no es un movimiento
    confirmada = belo.confirmar_operacion(cotizada["id"], "conversion")
    assert (confirmada["estado"], confirmada["aprobacion"]) == ("esperando_aprobacion", "esperando")
    assert confirmada["link"].endswith(cotizada["id"])
    assert saldo(belo, "USD") == Decimal("1150.00")                    # sin la aprobación de la persona, nada
    belo.simular_aprobacion(cotizada["id"])
    assert belo.obtener_transaccion(cotizada["id"])["estado"] == "completada"
    assert saldo(belo, "USD") == Decimal("867.39") and saldo(belo, "ARS") == Decimal("405001.50")


def test_pesos_colombianos_sin_decimales(belo):
    cotizada = belo.cotizar_conversion("USD", "COP", "10.00")
    assert "." not in cotizada["monto_destino"]


@pytest.mark.parametrize(("de", "a"), [("ARS", "USD"), ("USD", "USDC"), ("USD", "XYZ")])
def test_conversiones_que_no_se_usan(belo, de, a):
    with pytest.raises(ErrorBeloRechazo):
        belo.cotizar_conversion(de, a, "10.00")


def test_rechazada_o_vencida_no_mueve_nada(belo, reloj):
    belo.simular_deposito("1000.00")
    a = belo.cotizar_conversion("USD", "ARS", "100.00")
    belo.confirmar_operacion(a["id"], "conversion")
    belo.simular_aprobacion(a["id"], aprobar=False)
    assert belo.obtener_transaccion(a["id"])["aprobacion"] == "rechazada"
    b = belo.cotizar_conversion("USD", "ARS", "100.00")
    belo.confirmar_operacion(b["id"], "conversion")
    reloj.avanzar(16)
    assert (belo.obtener_transaccion(b["id"])["estado"], belo.obtener_transaccion(b["id"])["aprobacion"]) == (
        "fallida", "vencida")
    with pytest.raises(ValueError):
        belo.simular_aprobacion(b["id"])
    assert saldo(belo, "USD") == Decimal("1150.00")


def test_una_cotizacion_vencida_no_se_puede_confirmar(belo, reloj):
    c = belo.cotizar_conversion("USD", "ARS", "10.00")
    reloj.avanzar(16)
    with pytest.raises(ErrorBeloRechazo, match="vencida"):
        belo.confirmar_operacion(c["id"], "conversion")


def test_aprobada_sin_saldo_termina_fallida_sin_mover_nada(belo):
    c = belo.cotizar_conversion("USD", "ARS", "5000.00")
    belo.confirmar_operacion(c["id"], "conversion")
    belo.simular_aprobacion(c["id"])
    t = belo.obtener_transaccion(c["id"])
    assert (t["estado"], t["motivo"]) == ("fallida", "saldo_insuficiente")
    assert saldo(belo, "USD") == Decimal("150.00")


def test_confirmar_dos_veces_no_duplica(belo):
    belo.simular_deposito("1000.00")
    c = belo.cotizar_conversion("USD", "ARS", "100.00")
    primera = belo.confirmar_operacion(c["id"], "conversion")
    assert belo.confirmar_operacion(c["id"], "conversion") == primera
    belo.simular_aprobacion(c["id"])
    belo.confirmar_operacion(c["id"], "conversion")
    assert saldo(belo, "USD") == Decimal("1050.00")


def test_confirmar_con_otro_tipo_o_un_id_inexistente(belo):
    c = belo.cotizar_conversion("USD", "ARS", "10.00")
    with pytest.raises(ErrorBeloRechazo):
        belo.confirmar_operacion(c["id"], "transferencia")
    with pytest.raises(ErrorBeloRechazo):
        belo.confirmar_operacion("no-existe", "conversion")


# ---------------------------------------------------------------- transferencia en dos pasos


def test_transferencia_a_un_alias(belo):
    c = belo.cotizar_transferencia("internet.hogar", "ALIAS", "25000.00", "ARS")
    belo.confirmar_operacion(c["id"], "transferencia")
    belo.simular_aprobacion(c["id"])
    t = belo.obtener_transaccion(c["id"])
    assert (t["estado"], t["destino"], t["tipo_destino"]) == ("completada", "internet.hogar", "ALIAS")
    assert saldo(belo, "ARS") == Decimal("55000.00")


@pytest.mark.parametrize(("destino", "tipo", "moneda"), [("", "ALIAS", "ARS"), ("x", "PIX", "ARS"),
                                                         ("x", "ALIAS", "XYZ"), ("x" * 101, "ALIAS", "ARS")])
def test_transferencia_invalida(belo, destino, tipo, moneda):
    with pytest.raises(ErrorBeloRechazo):
        belo.cotizar_transferencia(destino, tipo, "10.00", moneda)


@pytest.mark.parametrize("monto", ["-5", "0", "1.001", "NaN", "1e50", "abc"])
def test_montos_invalidos(belo, monto):
    with pytest.raises(ErrorBeloRechazo):
        belo.cotizar_conversion("USD", "ARS", monto)
    with pytest.raises(ErrorBeloRechazo):
        belo.cotizar_transferencia("x", "ALIAS", monto, "ARS")


def test_una_misma_aprobacion_en_paralelo_mueve_dinero_una_sola_vez(belo):
    c = belo.cotizar_transferencia("x", "ALIAS", "1000.00", "ARS")
    belo.confirmar_operacion(c["id"], "transferencia")
    barrera, errores = threading.Barrier(6), []

    def aprobar():
        barrera.wait()
        try:
            belo.simular_aprobacion(c["id"])
        except ValueError as error:
            errores.append(error)

    hilos = [threading.Thread(target=aprobar) for _ in range(6)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(errores) == 5 and saldo(belo, "ARS") == Decimal("79000.00")


# ---------------------------------------------------------------- reconciliación y fallas


def test_consultar_operacion_para_la_reconciliacion(belo):
    belo.simular_deposito("1000.00")
    c = belo.cotizar_conversion("USD", "ARS", "10.00")
    assert belo.consultar_operacion("no-existe") == {"encontrada": False}
    belo.confirmar_operacion(c["id"], "conversion")
    assert belo.consultar_operacion(c["id"]) == {"encontrada": True, "estado": "esperando_aprobacion"}
    belo.simular_aprobacion(c["id"])
    r = belo.consultar_operacion(c["id"])
    assert r["encontrada"] is True and r["estado"] == "completada" and r["resultado"]["referencia_externa"] == c["id"]


def test_rechazada_se_reconcilia_como_no_ejecutada(belo):
    c = belo.cotizar_conversion("USD", "ARS", "10.00")
    belo.confirmar_operacion(c["id"], "conversion")
    belo.simular_aprobacion(c["id"], aprobar=False)
    assert belo.consultar_operacion(c["id"])["encontrada"] is False


def test_caida_antes_de_confirmar_no_confirma(belo):
    c = belo.cotizar_conversion("USD", "ARS", "10.00")
    belo.configurar_fallas("caida_antes")
    with pytest.raises(ErrorBeloNoDisponible):
        belo.confirmar_operacion(c["id"], "conversion")
    assert belo.obtener_transaccion(c["id"])["estado"] == "cotizada"


def test_timeout_despues_de_confirmar_quedo_confirmada(belo):
    c = belo.cotizar_conversion("USD", "ARS", "10.00")
    belo.configurar_fallas("timeout_despues")
    with pytest.raises(ErrorBeloNoDisponible):
        belo.confirmar_operacion(c["id"], "conversion")
    assert belo.consultar_operacion(c["id"])["estado"] == "esperando_aprobacion"


def test_modo_de_falla_desconocido(belo):
    with pytest.raises(ValueError):
        belo.configurar_fallas("explotar")


# ---------------------------------------------------------------- alcancías (las mueve la persona)


def test_la_persona_mueve_dinero_a_una_alcancia(belo):
    impuestos = alcancia(belo, "Impuestos")
    belo.simular_deposito("1000.00")
    belo.simular_deposito_en_alcancia(impuestos["id"], "200.00")
    assert alcancia(belo, "Impuestos")["saldo"] == "200.00" and saldo(belo, "USD") == Decimal("950.00")


def test_alcancia_sin_saldo_o_inexistente(belo):
    with pytest.raises(ValueError):
        belo.simular_deposito_en_alcancia(alcancia(belo, "Impuestos")["id"], "5000.00")
    with pytest.raises(ValueError):
        belo.simular_deposito_en_alcancia("99", "1.00")


# ---------------------------------------------------------------- persistencia y reinicio


def test_el_estado_sobrevive_a_un_reinicio_del_proceso(belo, reloj):
    id_ = belo.simular_deposito("25.00")
    otro = ClienteBeloSimulado(reloj=reloj)
    assert otro.obtener_movimientos()[0]["id"] == id_ and saldo(otro, "USD") == Decimal("175.00")


def test_un_estado_de_la_version_vieja_se_descarta(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    simulado.ESTADO.write_text(json.dumps({"cuentas": {"cuenta_usd": {"moneda": "USD", "disponible": "1"}}}), "utf-8")
    assert saldo(ClienteBeloSimulado(), "USD") == Decimal("150.00")


def test_reiniciar_demo(belo):
    belo.simular_deposito("1000.00")
    belo.configurar_fallas("caida_antes")
    belo.reiniciar_demo()
    assert belo.obtener_movimientos() == [] and saldo(belo, "USD") == Decimal("150.00")
    belo.cotizar_conversion("USD", "ARS", "1.00")                     # la falla se limpió


def test_obtener_belo_da_la_misma_instancia_aunque_se_pida_a_la_vez(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setattr(belo_pkg, "_instancia", None)
    instancias, barrera = [], threading.Barrier(16)

    def pedir():
        barrera.wait()
        instancias.append(id(belo_pkg.obtener_belo()))

    hilos = [threading.Thread(target=pedir) for _ in range(16)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(set(instancias)) == 1
    assert belo_pkg.obtener_belo() is belo_pkg.obtener_belo()
