"""Apartados de cada cobro: obligaciones (porcentaje exacto) y bolsillos (los recomienda el agente)."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.core.modelos import (
    Ingreso,
    Obligacion,
    Operacion,
    Reglas,
    ReglasIngresos,
    Saldo,
    TipoDecision,
    clave_de_intencion,
)
from backend.core.reglas import ContextoEvaluacion, evaluar


def test_sin_apartados_por_defecto_en_la_app():
    vacias = ReglasIngresos(obligaciones=[], bolsillos=[])
    assert vacias.porcentaje_impuestos == 0 and vacias.alcancia_impuestos is None
    assert vacias.apartado_obligatorio(Decimal(1000)) == 0


def test_las_reglas_viejas_pasan_a_una_obligacion_impuestos():
    ingresos = ReglasIngresos.model_validate({"porcentaje_impuestos": "15", "alcancia_impuestos": "9"})
    assert [(o.id, o.nombre, o.porcentaje, o.alcancia) for o in ingresos.obligaciones] == [
        ("impuestos", "Impuestos", Decimal(15), "9")]
    assert ReglasIngresos.model_validate({"porcentaje_impuestos": "0"}).obligaciones == []


def test_varias_obligaciones_suman_y_cada_una_redondea_como_su_operacion():
    ingresos = ReglasIngresos(obligaciones=[
        Obligacion(nombre="Impuestos", porcentaje=Decimal(20), alcancia="1"),
        Obligacion(nombre="Cuota del crédito", porcentaje=Decimal("12.5"), alcancia="5"),
    ], bolsillos=[])
    assert ingresos.porcentaje_impuestos == Decimal("32.5")
    assert ingresos.apartado_obligatorio(Decimal("333.33")) == Decimal("66.67") + Decimal("41.67")
    assert [o.id for o in ingresos.obligaciones] == ["impuestos", "cuota-del-credito"]


@pytest.mark.parametrize("ingresos", [
    {"obligaciones": [{"nombre": "A", "porcentaje": "60", "alcancia": "1"},
                      {"nombre": "B", "porcentaje": "50", "alcancia": "2"}]},          # pasan el 100%
    {"obligaciones": [{"nombre": "A", "porcentaje": "10", "alcancia": "1"}],
     "bolsillos": [{"nombre": "Viaje", "alcancia": "1"}]},                                # alcancía repetida
    {"obligaciones": [{"nombre": "A", "porcentaje": "0", "alcancia": "1"}]},             # 0% no es obligación
])
def test_apartados_invalidos(ingresos):
    with pytest.raises(ValidationError):
        ReglasIngresos.model_validate(ingresos)


def test_cada_obligacion_tiene_su_clave_por_ingreso():
    assert clave_de_intencion("separar_impuestos", "x", "ing", "5") == "separar_impuestos_ing_5"


def _reglas_con_cuota() -> Reglas:
    return Reglas(ingresos=ReglasIngresos(obligaciones=[
        Obligacion(nombre="Impuestos", porcentaje=Decimal(20), alcancia="1"),
        Obligacion(nombre="Cuota", porcentaje=Decimal(10), alcancia="5"),
    ], bolsillos=[]))


def _decidir(monto: str, destino: str, contexto_extra: dict | None = None):
    ingreso = Ingreso(monto=Decimal(1000), moneda="USD", cliente="x")
    op = Operacion(thread_id="h", agente="ingresos", tipo="separar_impuestos", monto=Decimal(monto), moneda="USD",
                   origen="cuenta_usd", destino=destino, motivo="m", ingreso_id=ingreso.id)
    contexto = ContextoEvaluacion(cotizaciones={"USD-ARS": Decimal(1150)}, ingreso=ingreso, **(contexto_extra or {}))
    saldos = [Saldo(cuenta="cuenta_usd", moneda="USD", disponible=Decimal(5000))]
    return evaluar(op, _reglas_con_cuota(), saldos, contexto)


def test_el_motor_verifica_el_porcentaje_de_cada_obligacion():
    assert _decidir("100.00", "5").decision == TipoDecision.AUTO          # 10% para la cuota
    assert _decidir("200.00", "5").decision == TipoDecision.REQUIERE_APROBACION
    assert _decidir("200.00", "1").decision == TipoDecision.AUTO          # 20% para impuestos


def test_el_motor_bloquea_una_alcancia_que_no_es_de_una_obligacion_y_la_segunda_vez():
    assert _decidir("100.00", "9").regla_aplicada == "ingresos.alcancia_distinta"
    repetida = _decidir("100.00", "5", {"obligaciones_del_ingreso": {"5"}})
    assert (repetida.decision, repetida.regla_aplicada) == (TipoDecision.BLOQUEADA, "ingresos.ya_repartido")
