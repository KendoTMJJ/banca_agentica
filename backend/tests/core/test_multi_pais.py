"""Multi-país: el mismo agente funciona con la moneda local de 7 países de LatAm."""

from decimal import Decimal

import pytest

from backend.belo.cotizaciones import PARES_BELO, FuenteCotizaciones
from backend.core.bitacora import listar_eventos
from backend.core.decision import (
    cotizaciones_respaldo,
    decidir_operacion,
    obtener_cotizaciones,
)
from backend.core.ingresos import registrar_ingreso
from backend.core.modelos import MONEDAS_LOCALES, EstadoOperacion, Moneda, Reglas
from backend.core.reglas import guardar_reglas

TASAS = {"ARS": "1729.03", "BRL": "5.55", "COP": "3439.31", "PEN": "3.40",
         "MXN": "19.29", "CLP": "1020.65", "BOB": "11.79"}


def mandato_colombia() -> Reglas:
    """Un freelancer en Bogotá: gastos en pesos colombianos y en dólares."""
    return Reglas.model_validate({
        "moneda_local": "COP",
        "pagos": {
            "comercios_permitidos": ["arriendo", "internet", "streaming_plus"],
            "gastos_fijos": [
                {"comercio": "arriendo", "monto": "1500000", "moneda": "COP", "prioridad": 1},
                {"comercio": "internet", "monto": "90000", "moneda": "COP", "prioridad": 1},
                {"comercio": "streaming_plus", "monto": "9.99", "moneda": "USD", "prioridad": 4},
            ],
        },
    })


class BeloLatam:
    def __init__(self, cop="200000.00", fuente="api"):
        self.cop, self.fuente = cop, fuente

    def obtener_saldos(self):
        return [{"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "1150.00"},
                {"cuenta": "cuenta_cop", "moneda": "COP", "disponible": self.cop}]

    def obtener_cotizacion(self, de, a):
        return {"tasa": TASAS[a], "fuente": self.fuente}


# ---------------------------------------------------------------- monedas y mandato


def test_siete_monedas_locales():
    assert {m.value for m in MONEDAS_LOCALES} == {"ARS", "BRL", "COP", "PEN", "MXN", "CLP", "BOB"}


def test_la_moneda_local_no_puede_ser_dolar():
    with pytest.raises(ValueError):
        Reglas.model_validate({"moneda_local": "USD"})


def test_un_mandato_no_mezcla_monedas_locales_de_otro_pais():
    # Mandato en Colombia con los gastos de la demo argentina (en ARS): incoherente.
    with pytest.raises(ValueError, match="gastos fijos"):
        Reglas.model_validate({"moneda_local": "COP"})


def test_mandato_de_colombia_valido():
    r = mandato_colombia()
    assert r.moneda_local == Moneda.COP
    assert r.pagos.gasto_fijo("arriendo").monto == Decimal(1500000)


# ---------------------------------------------------------------- cotización de Belo por país


def test_cada_moneda_local_tiene_su_par_de_belo():
    assert {a for (_, a) in PARES_BELO} == {m.value for m in MONEDAS_LOCALES}


@pytest.mark.parametrize(("moneda", "par"), [("BRL", "USDC/BRAt"), ("COP", "USDC/COLt"), ("MXN", "USDC/MEXt"),
                                             ("PEN", "USDC/PERt"), ("CLP", "USDC/CHLt"), ("BOB", "USDC/BOLt"),
                                             ("ARS", "USDC/ARS")])
def test_fuente_usa_el_par_twin_de_cada_pais(moneda, par, monkeypatch):
    monkeypatch.delenv("BELO_COTIZACION_OFFLINE", raising=False)
    respuesta = [{"pairCode": p, "bid": TASAS[m]} for (_, m), p in PARES_BELO.items()]
    c = FuenteCotizaciones(consultar=lambda: respuesta).obtener("USD", moneda)
    assert (c["tasa"], c["par_belo"], c["fuente"]) == (TASAS[moneda], par, "api")


def test_respaldo_por_pais_si_la_api_falla(monkeypatch):
    monkeypatch.delenv("BELO_COTIZACION_OFFLINE", raising=False)

    def caida():
        raise OSError("sin conexión")

    c = FuenteCotizaciones(consultar=caida).obtener("USD", "COP")
    assert (c["tasa"], c["fuente"]) == ("3400.00", "respaldo")


def test_nucleo_pide_la_cotizacion_de_la_moneda_local():
    c = obtener_cotizaciones(BeloLatam(), Moneda.COP)
    assert (c.cotizaciones, c.confiable, c.fuente) == ({"USD-COP": Decimal("3439.31")}, True, "api")


def test_sin_moneda_sigue_siendo_argentina():
    assert obtener_cotizaciones(BeloLatam()).cotizaciones == {"USD-ARS": Decimal("1729.03")}


@pytest.mark.parametrize(("moneda", "tasa"), [("COP", "999999"), ("BRL", "1729"), ("MXN", "0.5")])
def test_rango_razonable_por_pais(moneda, tasa):
    class BeloRaro(BeloLatam):
        def obtener_cotizacion(self, de, a):
            return {"tasa": tasa, "fuente": "api"}

    assert obtener_cotizaciones(BeloRaro(), moneda).confiable is False


def test_respaldo_por_moneda_en_el_nucleo():
    assert cotizaciones_respaldo(Moneda.COP) == {"USD-COP": Decimal("3400.00")}


# ---------------------------------------------------------------- de punta a punta en Colombia


def test_freelancer_en_bogota(crear_operacion):
    guardar_reglas(mandato_colombia())
    belo = BeloLatam()
    ingreso = registrar_ingreso("1000", "USD", "Cliente en Miami")

    impuestos = decidir_operacion(crear_operacion(ingreso_id=ingreso.id).id, belo=belo)
    assert impuestos.estado == EstadoOperacion.APROBADA

    # Tope: (1.590.000 − 200.000) COP / 3.439,31 = 404,15 USD
    conversion = crear_operacion(tipo="conversion", monto=Decimal("404.15"), moneda_destino="COP",
                                 destino="cuenta_cop", ingreso_id=ingreso.id)
    assert decidir_operacion(conversion.id, belo=belo).regla_aplicada == "conversion.gastos_fijos"

    def pagar(comercio, monto, moneda):
        origen = "cuenta_cop" if moneda == "COP" else "cuenta_usd"
        op = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(monto), moneda=moneda, origen=origen,
                             destino=f"comercio:{comercio}")
        return decidir_operacion(op.id, belo=BeloLatam(cop="1590000.00"))

    assert pagar("internet", "90000", "COP").estado == EstadoOperacion.APROBADA          # ≈ 26 USD
    assert pagar("arriendo", "1500000", "COP").regla_aplicada == "pagos.limite_sin_aprobacion"  # ≈ 436 USD


def test_aviso_de_respaldo_muestra_el_par_del_pais(crear_operacion, monkeypatch):
    monkeypatch.delenv("PERMITIR_COTIZACION_RESPALDO", raising=False)
    guardar_reglas(mandato_colombia())
    op = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(90000), moneda="COP", origen="cuenta_cop",
                         destino="comercio:internet")
    final = decidir_operacion(op.id, belo=BeloLatam(fuente="respaldo"))
    assert final.estado == EstadoOperacion.REQUIERE_APROBACION
    assert any("USD-COP" in e.mensaje for e in listar_eventos(operacion_id=op.id) if e.tipo == "cotizacion")


def test_cambiar_de_pais_con_operaciones_registradas_no_rompe(crear_operacion, decidir):
    """Pagos en ARS ya comprometidos y luego un mandato en COP (p. ej. la demo cambia de usuario)."""
    previo = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(25000), moneda="ARS", origen="cuenta_ars",
                             destino="comercio:gimnasio")  # otro comercio: "internet" contaría como ya pagado
    decidir(previo.id, "auto")
    guardar_reglas(mandato_colombia())
    nuevo = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(90000), moneda="COP", origen="cuenta_cop",
                            destino="comercio:internet")
    assert decidir_operacion(nuevo.id, belo=BeloLatam(cop="1590000.00")).estado == EstadoOperacion.APROBADA


def test_una_operacion_en_otra_moneda_local_no_sale_sola(crear_operacion):
    """Con mandato en COP, un pago en ARS no tiene cotización confiable para decidir: pregunta."""
    guardar_reglas(Reglas.model_validate({**mandato_colombia().model_dump(mode="json"),
                                          "pagos": {**mandato_colombia().pagos.model_dump(mode="json"),
                                                    "comercios_permitidos": ["arriendo", "internet",
                                                                             "streaming_plus", "libreria"]}}))

    class BeloConArs(BeloLatam):
        def obtener_saldos(self):
            return [*super().obtener_saldos(), {"cuenta": "cuenta_ars", "moneda": "ARS", "disponible": "900000"}]

    op = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(1000), moneda="ARS", origen="cuenta_ars",
                         destino="comercio:libreria")
    assert decidir_operacion(op.id, belo=BeloConArs()).estado == EstadoOperacion.REQUIERE_APROBACION
