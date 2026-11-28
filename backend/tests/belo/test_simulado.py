"""Simulador de Belo: una sola instancia y montos validados como un proveedor real."""

import threading

import pytest

import backend.belo as belo_pkg
from backend.belo import simulado
from backend.belo.simulado import ClienteBeloSimulado


@pytest.fixture
def belo(tmp_path, monkeypatch):
    """Simulador con su estado en una carpeta temporal (no toca backend/datos)."""
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    return cliente


def saldo(cliente, cuenta):
    return next(s["disponible"] for s in cliente.obtener_saldos() if s["cuenta"] == cuenta)


# ---------------------------------------------------------------- montos


@pytest.mark.parametrize("monto", ["-500", "0", "10.005", "NaN", "Infinity", "abc", ""])
def test_mover_rechaza_montos_invalidos_sin_tocar_saldos(belo, monto):
    antes = (saldo(belo, "cuenta_usd"), saldo(belo, "reserva_impuestos"))
    r = belo.mover_entre_cuentas("cuenta_usd", "reserva_impuestos", monto, "USD", f"k-{monto}")
    assert r == {"ok": False, "error": "parametro_invalido"}
    assert (saldo(belo, "cuenta_usd"), saldo(belo, "reserva_impuestos")) == antes


def test_monto_negativo_ya_no_invierte_la_transferencia(belo):
    belo.mover_entre_cuentas("cuenta_usd", "reserva_impuestos", "-500", "USD", "k-neg")
    assert saldo(belo, "cuenta_usd") == "150.00"
    assert saldo(belo, "reserva_impuestos") == "0.00"


def test_movimiento_valido_sigue_funcionando_e_idempotente(belo):
    r1 = belo.mover_entre_cuentas("cuenta_usd", "reserva_impuestos", "100", "USD", "k1")
    r2 = belo.mover_entre_cuentas("cuenta_usd", "reserva_impuestos", "100.00", "USD", "k1")
    assert r1 == r2 and r1["ok"] is True
    assert saldo(belo, "cuenta_usd") == "50.00"
    assert belo.mover_entre_cuentas("cuenta_usd", "reserva_impuestos", "20", "USD", "k1")["error"] == "clave_reutilizada"


@pytest.mark.parametrize(("monto", "moneda"), [("-10", "USD"), ("0.001", "USD"), ("100", "ARS")])
def test_simular_ingreso_rechaza_datos_invalidos(belo, monto, moneda):
    with pytest.raises(ValueError):
        belo.simular_ingreso("Estudio Norte", monto, moneda)
    assert saldo(belo, "cuenta_usd") == "150.00"


def test_simular_ingreso_valido(belo):
    belo.simular_ingreso("Estudio Norte", "1000", "USD")
    assert saldo(belo, "cuenta_usd") == "1150.00"


# ---------------------------------------------------------------- una sola instancia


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
