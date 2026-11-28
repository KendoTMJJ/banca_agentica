"""tope_conversion_actual(): un solo cálculo del tope, el mismo con el que decide el motor."""

from decimal import Decimal

import pytest

from backend.core.decision import decidir_operacion, tope_conversion_actual
from backend.core.ingresos import registrar_ingreso
from backend.core.modelos import EstadoOperacion, Operacion, Saldo
from backend.core.operaciones import guardar_operacion
from backend.core.reglas import obtener_reglas


class BeloFalso:
    def __init__(self, fuente="api", tasa="1150.00", ars="80000.00"):
        self.fuente, self.tasa, self.ars = fuente, tasa, ars

    def obtener_saldos(self):
        return [{"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "1150.00"},
                {"cuenta": "cuenta_ars", "moneda": "ARS", "disponible": self.ars}]

    def obtener_cotizacion(self, de, a):
        return {"tasa": self.tasa, "fuente": self.fuente}


def saldos(belo):
    return [Saldo(**s) for s in belo.obtener_saldos()]


def conversion(monto, belo) -> Operacion:
    ingreso = registrar_ingreso("1000.00", "USD", "Estudio Norte")
    op = guardar_operacion(Operacion(
        thread_id="h", agente="ingresos", tipo="conversion", monto=Decimal(monto), moneda="USD",
        moneda_destino="ARS", origen="cuenta_usd", destino="cuenta_ars", motivo="gastos fijos",
        ingreso_id=ingreso.id))
    return decidir_operacion(op.id, belo)


@pytest.fixture(autouse=True)
def sin_respaldo_permitido(monkeypatch):
    monkeypatch.delenv("PERMITIR_COTIZACION_RESPALDO", raising=False)


def test_calcula_el_tope_de_la_demo():
    belo = BeloFalso()
    t = tope_conversion_actual(obtener_reglas(), saldos(belo), belo)
    # (350000 + 25000 + 30000 − 80000) / 1150 = 282.61 (redondeado hacia arriba)
    assert t.tope == Decimal("282.61") and t.tasa == Decimal("1150.00")
    assert t.cotizacion.confiable is True and t.cotizacion.fuente == "api" and not t.falta_cotizacion


def test_lo_que_calcula_es_exactamente_lo_que_el_motor_deja_pasar_solo():
    belo = BeloFalso()
    t = tope_conversion_actual(obtener_reglas(), saldos(belo), belo)
    decidida = conversion(t.tope, belo)
    assert decidida.estado == EstadoOperacion.APROBADA and decidida.regla_aplicada == "conversion.gastos_fijos"


def test_un_centavo_mas_que_el_tope_ya_pide_aprobacion():
    belo = BeloFalso()
    t = tope_conversion_actual(obtener_reglas(), saldos(belo), belo)
    assert conversion(t.tope + Decimal("0.01"), belo).estado == EstadoOperacion.REQUIERE_APROBACION


def test_lo_comprometido_baja_el_tope_igual_que_en_el_motor():
    belo = BeloFalso()
    conversion("200.00", belo)                                  # aprobada: ya cuenta como comprometida
    t = tope_conversion_actual(obtener_reglas(), saldos(belo), belo)
    assert t.tope == Decimal("82.61")
    assert t.salidas_en_curso["cuenta_usd"] == Decimal("200.00")


def test_sin_cotizacion_confiable_calcula_con_el_respaldo_y_el_motor_pregunta():
    belo = BeloFalso(fuente="respaldo")
    t = tope_conversion_actual(obtener_reglas(), saldos(belo), belo)
    assert t.cotizacion.confiable is False and t.tope == Decimal("282.61")      # respaldo: 1150
    decidida = conversion(t.tope, belo)
    assert decidida.estado == EstadoOperacion.REQUIERE_APROBACION
    assert decidida.regla_aplicada == "conversion.sin_cotizacion"


def test_si_ya_alcanza_la_moneda_local_el_tope_es_cero():
    belo = BeloFalso(ars="500000.00")
    assert tope_conversion_actual(obtener_reglas(), saldos(belo), belo).tope == 0
