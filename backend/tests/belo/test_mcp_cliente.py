"""ClienteBeloMCP: traduce Belo real a la interfaz del núcleo, sin internet (sesión falsa)."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from backend.belo import ErrorBeloNoDisponible, ErrorBeloRechazo
from backend.belo.mcp import (
    ClienteBeloMCP,
    ErrorBeloHerramienta,
    normalizar_transaccion,
)


class SesionFalsa:
    def __init__(self, respuestas, errores=()):
        self.respuestas, self.errores, self.llamadas = respuestas, set(errores), []

    async def call_tool(self, nombre, argumentos):
        self.llamadas.append((nombre, argumentos))
        if nombre in self.errores:
            return SimpleNamespace(isError=True, structuredContent=None, content=[])
        return SimpleNamespace(isError=False, structuredContent=self.respuestas.get(nombre), content=[])


_ABIERTOS: list[ClienteBeloMCP] = []


@pytest.fixture(autouse=True)
def _cerrar_clientes():
    """Cada cliente abre su sesión en un hilo: se cierra al terminar la prueba."""
    yield
    while _ABIERTOS:
        _ABIERTOS.pop().cerrar()


def cliente(sesion, **kw):
    @asynccontextmanager
    async def abrir():
        yield sesion

    nuevo = ClienteBeloMCP(abrir_sesion=abrir, exigir_login=False, **kw)
    _ABIERTOS.append(nuevo)
    return nuevo


SALDOS = {"data": [
    {"currencyCode": "BTC", "type": "crypto", "available": "0.5"},
    {"currencyCode": "USDT", "type": "stablecoin", "available": "150.000000", "yield": {"rate": "5.00%"}},
    {"currencyCode": "ARGt", "type": "fiat_token", "available": "80000.00", "yield": {"rate": "35.00%"}},
    {"currencyCode": "COLt", "type": "fiat_token", "available": "1000"},
]}


def test_saldos_con_los_codigos_de_belo_traducidos_y_sin_cripto():
    saldos = cliente(SesionFalsa({"belo_get_balances": SALDOS})).obtener_saldos()
    assert saldos == [
        {"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "150.000000"},
        {"cuenta": "cuenta_ars", "moneda": "ARS", "disponible": "80000.00"},
        {"cuenta": "cuenta_cop", "moneda": "COP", "disponible": "1000"},
    ]


def test_rendimientos_por_moneda():
    assert cliente(SesionFalsa({"belo_get_balances": SALDOS})).obtener_rendimientos() == {
        "USD": "5.00%", "ARS": "35.00%"}


def test_alcancias():
    vaults = {"data": [{"id": 1295, "details": {"name": "Impuestos", "goal": "100"}, "balance": "40.00",
                        "currencyCode": "USDT", "rate": "5.00%", "isYieldActive": True}]}
    sesion = SesionFalsa({"belo_list_vaults": vaults})
    assert cliente(sesion).obtener_alcancias("USD") == [
        {"id": "1295", "nombre": "Impuestos", "moneda": "USD", "saldo": "40.00", "rendimiento": "5.00%"}]
    assert sesion.llamadas == [("belo_list_vaults", {"currencyCode": "USDT"})]


def test_movimientos_normalizados_y_filtros():
    crudo = {"id": "tx-1", "type": "deposit", "status": "success", "currency": "USDT", "amount": "5.123456",
             "createdAt": "2026-11-28T10:00:00Z", "receipt": {"counterparty": {"name": "Ana <b>", "belotag": "$ana"}}}
    sesion = SesionFalsa({"belo_list_transactions": {"data": [crudo], "pagination": {}}})
    movimientos = cliente(sesion).obtener_movimientos(desde="2026-11-27T00:00:00Z", limite=500)
    assert movimientos[0] == {"id": "tx-1", "tipo": "deposito", "estado": "completada", "aprobacion": None,
                              "codigo_belo": "USDT", "moneda": "USD", "monto": "5.123456",
                              "fecha": "2026-11-28T10:00:00Z", "contraparte": "Ana <b>", "contraparte_belotag": "$ana",
                              "destino": None, "entrante": True}
    assert sesion.llamadas == [("belo_list_transactions", {"limit": 100, "from": "2026-11-27T00:00:00Z"})]


@pytest.mark.parametrize(("crudo", "entrante"), [
    ({"type": "deposit"}, True), ({"type": "transfer", "direction": "incoming"}, True),
    ({"type": "transfer"}, False), ({"type": "swap"}, False), ({"type": "transfer", "direction": "out"}, False),
])
def test_solo_es_entrante_lo_que_claramente_entra(crudo, entrante):
    assert normalizar_transaccion({"id": "x", **crudo})["entrante"] is entrante


@pytest.mark.parametrize(("estado", "esperado"), [
    ("success", {"encontrada": True, "estado": "completada", "resultado": {"referencia_externa": "tx-9"}}),
    ("failed", {"encontrada": False, "estado": "fallida", "motivo": "rechazada"}),
    ("pending", {"encontrada": True, "estado": "procesando"}),
    ("awaiting_approval", {"encontrada": True, "estado": "esperando_aprobacion"}),
])
def test_consultar_operacion_para_la_reconciliacion(estado, esperado):
    transaccion = {"data": {"id": "tx-9", "status": estado, "approval": {"status": "rejected"}}}
    resultado = cliente(SesionFalsa({"belo_get_transaction": transaccion})).consultar_operacion("tx-9")
    assert resultado == esperado


def test_si_belo_falla_al_reconciliar_no_se_da_por_no_ejecutada():
    # Antes un error de Belo (p. ej. sin permiso) devolvía "no encontrada" y la operación se marcaba
    # fallida aunque pudiera haberse ejecutado. Ahora sigue por verificar.
    with pytest.raises(ErrorBeloNoDisponible):
        cliente(SesionFalsa({}, errores={"belo_get_transaction"})).consultar_operacion("x")


def test_obtener_transaccion_con_aprobacion():
    transaccion = {"data": {"id": "tx-3", "type": "swap", "status": "awaiting_approval",
                            "approval": {"status": "awaiting"}, "currency": "USDT", "amount": "10.00"}}
    t = cliente(SesionFalsa({"belo_get_transaction": transaccion})).obtener_transaccion("tx-3")
    assert (t["tipo"], t["estado"], t["aprobacion"], t["moneda"]) == ("conversion", "esperando_aprobacion",
                                                                      "esperando", "USD")


# ---------------------------------------------------------------- escrituras en dos pasos


def test_cotizar_conversion_arma_el_par_de_belo():
    sesion = SesionFalsa({"belo_preview_swap": {"data": {"id": "tx-c", "price": "1150.00", "expiresAt": "2026-11-28T10:15:00Z"}}})
    c = cliente(sesion).cotizar_conversion("USD", "ARS", "10.00")
    assert sesion.llamadas == [("belo_preview_swap", {"pairCode": "USDT/ARGt", "type": "SELL",
                                                      "quoteAmount": "10.00", "quoteCurrency": "USDT"})]
    assert (c["id"], c["tipo"], c["estado"], c["precio"], c["vence"]) == (
        "tx-c", "conversion", "cotizada", "1150.00", "2026-11-28T10:15:00Z")


@pytest.mark.parametrize(("de", "a"), [("ARS", "USD"), ("USD", "USDC"), ("USD", "XYZ")])
def test_conversiones_que_no_usamos_se_rechazan_sin_llamar_a_belo(de, a):
    sesion = SesionFalsa({})
    with pytest.raises(ErrorBeloRechazo):
        cliente(sesion).cotizar_conversion(de, a, "10.00")
    assert sesion.llamadas == []


def test_cotizar_transferencia():
    sesion = SesionFalsa({"belo_preview_transfer": {"data": {"id": "tx-t", "fee": "0.00", "expiresAt": "x"}}})
    t = cliente(sesion).cotizar_transferencia("alquiler.depto", "ALIAS", "350000.00", "ARS")
    assert sesion.llamadas == [("belo_preview_transfer", {"address": "alquiler.depto", "addressType": "ALIAS",
                                                          "quoteAmount": "350000.00", "currency": "ARGt",
                                                          "quoteCurrency": "ARGt"})]
    assert (t["id"], t["tipo"], t["comision"]) == ("tx-t", "transferencia", "0.00")


@pytest.mark.parametrize(("tipo", "herramienta"), [("conversion", "belo_confirm_swap"),
                                                   ("transferencia", "belo_confirm_transfer")])
def test_confirmar_pide_la_aprobacion_y_no_espera(tipo, herramienta):
    sesion = SesionFalsa({herramienta: {"data": {"status": "awaiting_approval", "approvalExpiresAt": "x"}}})
    r = cliente(sesion).confirmar_operacion("tx-1", tipo)
    assert sesion.llamadas == [(herramienta, {"transactionId": "tx-1"})]      # sin waitForApproval
    assert (r["estado"], r["aprobacion"], r["vence_aprobacion"]) == ("esperando_aprobacion", "esperando", "x")


def test_confirmar_con_link_de_aprobacion():
    sesion = SesionFalsa({"belo_confirm_swap": {"url": "https://belo.app/aprobar/abc"}})
    assert cliente(sesion).confirmar_operacion("tx-1", "conversion")["link"] == "https://belo.app/aprobar/abc"


def test_si_belo_rechaza_una_escritura_es_un_rechazo_definitivo():
    with pytest.raises(ErrorBeloRechazo):
        cliente(SesionFalsa({}, errores={"belo_confirm_swap"})).confirmar_operacion("tx-1", "conversion")
    with pytest.raises(ErrorBeloRechazo):
        cliente(SesionFalsa({})).confirmar_operacion("tx-1", "pago_con_tarjeta")


def test_un_error_de_belo_se_trata_como_no_disponible():
    with pytest.raises(ErrorBeloHerramienta):
        cliente(SesionFalsa({}, errores={"belo_get_balances"})).obtener_saldos()
    assert issubclass(ErrorBeloHerramienta, ErrorBeloNoDisponible)


def test_una_caida_de_la_conexion_abre_una_sesion_nueva_la_proxima_vez():
    aperturas = []

    class SesionQueSeCae(SesionFalsa):
        async def call_tool(self, nombre, argumentos):
            if not aperturas[1:]:
                raise ConnectionError("se cortó")
            return await super().call_tool(nombre, argumentos)

    @asynccontextmanager
    async def abrir():
        aperturas.append(1)
        yield SesionQueSeCae({"belo_get_balances": SALDOS})

    c = ClienteBeloMCP(abrir_sesion=abrir, exigir_login=False)
    _ABIERTOS.append(c)
    with pytest.raises(ErrorBeloNoDisponible):
        c.obtener_saldos()
    assert len(c.obtener_saldos()) == 3 and len(aperturas) == 2


def test_si_belo_tarda_corta_con_no_disponible():
    import asyncio

    class SesionLenta(SesionFalsa):
        async def call_tool(self, nombre, argumentos):
            await asyncio.sleep(2)

    with pytest.raises(ErrorBeloNoDisponible, match="a tiempo"):
        cliente(SesionLenta({}), segundos=0.2).obtener_saldos()


def test_sin_login_avisa_como_conectarse(monkeypatch, tmp_path):
    from backend.belo import mcp

    monkeypatch.setattr(mcp, "ARCHIVO_TOKENS", tmp_path / "no-existe.json")
    with pytest.raises(ErrorBeloNoDisponible, match="inicia sesión desde la app"):
        ClienteBeloMCP(exigir_login=True).obtener_saldos()


def test_por_defecto_se_usa_belo_real_y_en_pruebas_el_simulador(monkeypatch):
    import backend.belo as paquete

    monkeypatch.setattr(paquete, "_instancia", None)
    monkeypatch.setenv("BELO_MODO", "mcp")
    assert type(paquete.obtener_belo()).__name__ == "ClienteBeloMCP"
    monkeypatch.setattr(paquete, "_instancia", None)
    monkeypatch.setenv("BELO_MODO", "simulado")
    assert type(paquete.obtener_belo()).__name__ == "ClienteBeloSimulado"
    monkeypatch.setattr(paquete, "_instancia", None)


def test_la_sesion_se_abre_y_se_cierra_en_la_misma_tarea_y_se_puede_reabrir():
    import asyncio

    tareas = {"abre": [], "cierra": []}

    @asynccontextmanager
    async def abrir():
        tareas["abre"].append(asyncio.current_task())
        try:
            yield SesionFalsa({"belo_get_balances": SALDOS})
        finally:
            tareas["cierra"].append(asyncio.current_task())

    c = ClienteBeloMCP(abrir_sesion=abrir, exigir_login=False)
    _ABIERTOS.append(c)
    assert c.obtener_saldos()
    c.cerrar()
    assert len(tareas["cierra"]) == 1 and tareas["abre"][0] is tareas["cierra"][0]   # anyio lo exige

    assert c.obtener_saldos()          # después de cerrar, la próxima llamada abre otra sesión
    c.cerrar()
    assert len(tareas["abre"]) == 2 and tareas["abre"][1] is tareas["cierra"][1]


def test_si_la_sesion_no_abre_la_llamada_falla_como_no_disponible():
    @asynccontextmanager
    async def abrir():
        raise OSError("sin red")
        yield  # pragma: no cover

    c = ClienteBeloMCP(abrir_sesion=abrir, exigir_login=False)
    with pytest.raises(ErrorBeloNoDisponible):
        c.obtener_saldos()
    c.cerrar()


def test_consultas_simultaneas_abren_una_sola_sesion():
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    aperturas = []

    @asynccontextmanager
    async def abrir():
        aperturas.append(1)
        await asyncio.sleep(0.05)          # abrir la sesión tarda: las otras llamadas llegan mientras tanto
        yield SesionFalsa({"belo_list_vaults": {"data": []}, "belo_get_balances": SALDOS})

    c = ClienteBeloMCP(abrir_sesion=abrir, exigir_login=False)
    _ABIERTOS.append(c)
    with ThreadPoolExecutor(max_workers=4) as hilos:
        resultados = list(hilos.map(lambda _: c.obtener_alcancias(), range(4)))
    assert resultados == [[]] * 4 and len(aperturas) == 1


def test_las_lecturas_se_reutilizan_y_una_escritura_las_borra(monkeypatch):
    monkeypatch.setenv("BELO_CACHE_LECTURAS_SEGUNDOS", "30")
    sesion = SesionFalsa({"belo_get_balances": SALDOS, "belo_preview_transfer": {"data": {"id": "tx-1"}}})
    c = cliente(sesion)
    c.obtener_saldos()
    c.obtener_saldos()
    assert [n for n, _ in sesion.llamadas].count("belo_get_balances") == 1   # la segunda salió del caché
    c.cotizar_transferencia("alias.x", "ALIAS", "10.00", "ARS")
    c.obtener_saldos()
    assert [n for n, _ in sesion.llamadas].count("belo_get_balances") == 2   # después de escribir, se lee de nuevo


def test_sin_cache_siempre_se_consulta(monkeypatch):
    monkeypatch.setenv("BELO_CACHE_LECTURAS_SEGUNDOS", "0")
    sesion = SesionFalsa({"belo_get_balances": SALDOS})
    c = cliente(sesion)
    c.obtener_saldos()
    c.obtener_saldos()
    assert [n for n, _ in sesion.llamadas].count("belo_get_balances") == 2
