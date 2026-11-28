"""obtener_cotizacion(): API pública de Belo con respaldo explícito (sin usar internet)."""

import pytest

from backend.belo.cotizaciones import FuenteCotizaciones

RESPUESTA_API = [
    {"pairCode": "BTC/ARS", "bid": "103043550.75", "ask": "106340576.99"},
    {"pairCode": "USDC/ARS", "bid": "1728.9942125999999998", "ask": "1754.25494124999"},
]


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def fuente(respuesta=None, error=None, reloj=None):
    llamadas = []

    def consultar():
        llamadas.append(1)
        if error:
            raise error
        return respuesta

    return FuenteCotizaciones(consultar=consultar, reloj=reloj or Reloj()), llamadas


@pytest.fixture(autouse=True)
def en_linea(monkeypatch):
    monkeypatch.delenv("BELO_COTIZACION_OFFLINE", raising=False)


def test_usa_el_bid_de_usdc_ars():
    f, _ = fuente(RESPUESTA_API)
    c = f.obtener("USD", "ARS")
    assert (c["tasa"], c["fuente"], c["par_belo"], c["precio"]) == ("1728.99", "api", "USDC/ARS", "bid")


@pytest.mark.parametrize(("respuesta", "error"), [
    (None, OSError("sin conexión")),
    (None, TimeoutError("timeout")),
    ([{"pairCode": "BTC/ARS", "bid": "1"}], None),           # falta el par
    ([{"pairCode": "USDC/ARS", "bid": "0"}], None),          # tasa inválida
    ([{"pairCode": "USDC/ARS", "bid": "abc"}], None),        # no es número
    ([{"pairCode": "USDC/ARS"}], None),                      # falta el precio
    ({"no": "es una lista"}, None),                          # forma inesperada
])
def test_si_la_api_falla_usa_respaldo_y_lo_dice(respuesta, error):
    f, _ = fuente(respuesta, error)
    c = f.obtener("USD", "ARS")
    assert (c["tasa"], c["fuente"]) == ("1150.00", "respaldo")


def test_guarda_la_cotizacion_unos_minutos():
    reloj = Reloj()
    f, llamadas = fuente(RESPUESTA_API, reloj=reloj)
    f.obtener("USD", "ARS")
    reloj.t = 299
    f.obtener("USD", "ARS")
    assert len(llamadas) == 1
    reloj.t = 301
    f.obtener("USD", "ARS")
    assert len(llamadas) == 2


def test_tras_un_fallo_reintenta_pronto():
    reloj = Reloj()
    f, llamadas = fuente(error=OSError("caída"), reloj=reloj)
    f.obtener("USD", "ARS")
    reloj.t = 31
    f.obtener("USD", "ARS")
    assert len(llamadas) == 2


def test_modo_offline_no_consulta_la_api(monkeypatch):
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    f, llamadas = fuente(RESPUESTA_API)
    assert f.obtener("USD", "ARS")["fuente"] == "respaldo"
    assert llamadas == []


def test_par_no_soportado():
    f, _ = fuente(RESPUESTA_API)
    with pytest.raises(ValueError):
        f.obtener("EUR", "ARS")


def test_una_sola_consulta_sirve_para_los_siete_paises():
    """La API de Belo responde 429 si se la llama seguido: nunca una consulta por país."""
    respuesta = [{"pairCode": p, "bid": "10.00"} for p in
                 ("USDC/ARS", "USDC/BRAt", "USDC/COLt", "USDC/PERt", "USDC/MEXt", "USDC/CHLt", "USDC/BOLt")]
    f, llamadas = fuente(respuesta)
    for moneda in ("ARS", "BRL", "COP", "PEN", "MXN", "CLP", "BOB"):
        assert f.obtener("USD", moneda)["fuente"] == "api"
    assert len(llamadas) == 1


def test_si_belo_limita_la_frecuencia_no_se_insiste():
    import urllib.error

    reloj = Reloj()
    f, llamadas = fuente(error=urllib.error.HTTPError("u", 429, "Too Many Requests", None, None), reloj=reloj)
    assert f.obtener("USD", "COP")["fuente"] == "respaldo"
    assert f.obtener("USD", "BRL")["fuente"] == "respaldo"
    assert len(llamadas) == 1  # no se vuelve a consultar dentro de los 30 s
