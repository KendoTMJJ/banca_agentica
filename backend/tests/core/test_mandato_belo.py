"""El mandato con los datos que pide Belo: destinos de los gastos fijos y alcancías."""

import pytest
from pydantic import ValidationError

from backend.belo.cliente import TIPOS_DE_DESTINO
from backend.core.modelos import DestinoPago, GastoFijo, Reglas, TipoDestino

# ---------------------------------------------------------------- destino de los gastos fijos


def test_los_tipos_de_destino_son_los_de_belo():
    assert {t.value for t in TipoDestino} == set(TIPOS_DE_DESTINO)


def test_los_gastos_de_la_demo_tienen_a_donde_pagar():
    assert all(g.destino is not None for g in Reglas().pagos.gastos_fijos)


@pytest.mark.parametrize("destino", [
    {"direccion": "", "tipo": "ALIAS"},
    {"direccion": "   ", "tipo": "ALIAS"},
    {"direccion": "x" * 101, "tipo": "ALIAS"},
    {"direccion": "mi.alias", "tipo": "IBAN"},
])
def test_rechaza_destinos_invalidos(destino):
    with pytest.raises(ValidationError):
        DestinoPago.model_validate(destino)


def test_la_direccion_se_guarda_sin_espacios():
    assert DestinoPago(direccion="  mi.alias ", tipo=TipoDestino.ALIAS).direccion == "mi.alias"


def test_un_gasto_guardado_sin_destino_sigue_cargando():
    gasto = GastoFijo.model_validate({"comercio": "internet", "monto": "25000.00", "moneda": "ARS"})
    assert gasto.destino is None
