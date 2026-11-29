"""API HTTP: cada endpoint, sus errores y el orden seguro de la demo (sin internet ni LLM)."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.api import dependencias as deps
from backend.app import app
from backend.belo import ErrorBeloNoDisponible
from backend.core.bitacora import listar_eventos
from backend.core.ejecucion import ejecutar_operacion
from backend.core.ingresos import obtener_ingreso
from backend.core.operaciones import listar_operaciones

OBTENER_BELO_ORIGINAL = deps.obtener_cliente_belo
OBTENER_FLUJO_ORIGINAL = deps.obtener_flujo


class BeloFalso:
    def __init__(self):
        self.usd = Decimal("150.00")
        self.movimientos = []
        self.caido = False
        self.reiniciado = 0

    def obtener_saldos(self):
        if self.caido:
            raise ErrorBeloNoDisponible("timeout")
        return [{"cuenta": "cuenta_usd", "moneda": "USD", "disponible": str(self.usd)},
                {"cuenta": "cuenta_ars", "moneda": "ARS", "disponible": "900000.00"}]

    def obtener_cotizacion(self, de, a):
        return {"tasa": {"ARS": "1729.00", "COP": "3439.00"}[a], "fuente": "api"}

    def simular_deposito(self, monto, moneda="USD", de=""):
        self.usd += Decimal(monto)
        self.movimientos.append({"id": f"dep-{len(self.movimientos) + 1}", "tipo": "deposito", "estado": "completada",
                                 "moneda": moneda, "monto": str(monto), "entrante": True, "contraparte": de,
                                 "codigo_belo": "USDT", "fecha": "2026-11-28T10:00:00+00:00"})
        return self.movimientos[-1]["id"]

    def obtener_movimientos(self, desde=None, tipo=None, limite=50):
        return list(reversed(self.movimientos))

    def reiniciar_demo(self):
        self.usd, self.reiniciado = Decimal("150.00"), self.reiniciado + 1


class FlujoNoEncontrado(Exception):
    """Igual nombre que la del grafo: la API la reconoce por nombre."""


class BeloConConsulta(BeloFalso):
    def __init__(self, respuesta):
        super().__init__()
        self.respuesta = respuesta

    def consultar_operacion(self, _clave):
        return self.respuesta


def _desconocida(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "auto")

    def belo_caido(_op):
        raise ErrorBeloNoDisponible("timeout")

    return ejecutar_operacion(op.id, belo_caido)


class FlujoFalso:
    provisional = False

    def __init__(self):
        self.eventos, self.reanudados, self.falla_al_reanudar, self.falla_al_iniciar = [], [], False, False
        self.estados: dict[str, dict] = {}
        self.reiniciados = 0

    def iniciar(self, evento):
        self.eventos.append(evento)
        if self.falla_al_iniciar:
            raise ErrorBeloNoDisponible("timeout al decidir")
        return "hilo-demo"

    def reanudar(self, thread_id):
        if self.falla_al_reanudar:
            raise RuntimeError("el grafo falló")
        if thread_id == "hilo-inexistente":
            raise FlujoNoEncontrado(thread_id)
        self.reanudados.append(thread_id)

    def estado(self, thread_id):
        if thread_id not in self.estados:
            raise FlujoNoEncontrado(thread_id)
        return self.estados[thread_id]

    def reiniciar(self):
        self.reiniciados += 1
        return 3


@pytest.fixture
def entorno(monkeypatch):
    belo, flujo = BeloFalso(), FlujoFalso()
    monkeypatch.setattr(deps, "obtener_cliente_belo", lambda: belo)  # lo usa el arranque
    app.dependency_overrides[OBTENER_BELO_ORIGINAL] = lambda: belo
    app.dependency_overrides[OBTENER_FLUJO_ORIGINAL] = lambda: flujo
    with TestClient(app) as cliente:
        yield cliente, belo, flujo
    app.dependency_overrides.clear()


# ---------------------------------------------------------------- sistema


def test_salud_y_cors(entorno):
    cliente, _, _ = entorno
    r = cliente.get("/salud", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 200 and r.json()["estado"] == "ok"
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_otro_origen_no_recibe_permiso_cors(entorno):
    cliente, _, _ = entorno
    r = cliente.get("/salud", headers={"Origin": "http://sitio-ajeno.com"})
    assert "access-control-allow-origin" not in r.headers


# ---------------------------------------------------------------- operaciones


def test_listar_y_ver_operaciones_con_montos_como_texto(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    lista = cliente.get("/operaciones").json()
    assert [o["id"] for o in lista] == [op.id]
    assert lista[0]["monto"] == "200.00"
    assert cliente.get("/operaciones?estado=requiere_aprobacion").json()[0]["id"] == op.id
    assert cliente.get("/operaciones?estado=ejecutada").json() == []
    assert cliente.get(f"/operaciones/{op.id}").json()["estado"] == "requiere_aprobacion"


def test_operacion_inexistente_da_404(entorno):
    cliente, _, _ = entorno
    r = cliente.get("/operaciones/no-existe")
    assert r.status_code == 404 and "no-existe" in r.json()["detail"]


def test_aprobar_registra_quien_y_reanuda_el_flujo(entorno, crear_operacion, decidir):
    cliente, _, flujo = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    r = cliente.post(f"/operaciones/{op.id}/aprobar", json={"aprobado_por": "valentina", "comentario": "desde el celular"})
    assert r.status_code == 200 and r.json()["estado"] == "aprobada"
    assert flujo.reanudados == [op.thread_id]
    assert any("aprobada por valentina: desde el celular" in e.mensaje for e in listar_eventos(operacion_id=op.id))


def test_aprobar_sin_cuerpo_usa_persona(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    assert cliente.post(f"/operaciones/{op.id}/aprobar").status_code == 200


def test_aprobar_dos_veces_da_409(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    cliente.post(f"/operaciones/{op.id}/aprobar")
    r = cliente.post(f"/operaciones/{op.id}/aprobar")
    assert r.status_code == 409


def test_aprobar_un_pago_duplicado_da_409(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    datos = {"agente": "pagos", "tipo": "pago", "monto": Decimal(350000), "moneda": "ARS", "origen": "cuenta_ars",
             "destino": "comercio:alquiler"}
    a, b = crear_operacion(**datos), crear_operacion(**datos)
    decidir(a.id, "requiere_aprobacion")
    decidir(b.id, "requiere_aprobacion")
    assert cliente.post(f"/operaciones/{a.id}/aprobar").status_code == 200
    r = cliente.post(f"/operaciones/{b.id}/aprobar")
    assert r.status_code == 409 and "alquiler" in r.json()["detail"]


def test_rechazar(entorno, crear_operacion, decidir):
    cliente, _, flujo = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    r = cliente.post(f"/operaciones/{op.id}/rechazar", json={"aprobado_por": "valentina"})
    assert r.json()["estado"] == "rechazada" and flujo.reanudados == [op.thread_id]


def test_si_el_grafo_falla_al_reanudar_la_aprobacion_queda_y_se_registra(entorno, crear_operacion, decidir):
    cliente, _, flujo = entorno
    flujo.falla_al_reanudar = True
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    r = cliente.post(f"/operaciones/{op.id}/aprobar")
    assert r.status_code == 200 and r.json()["estado"] == "aprobada"
    assert any(e.tipo == "error" for e in listar_eventos(operacion_id=op.id))


def test_reanudar_tras_una_falla(entorno, crear_operacion, decidir):
    cliente, _, flujo = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    assert cliente.post(f"/operaciones/{op.id}/reanudar").status_code == 409   # aún no hay decisión
    flujo.falla_al_reanudar = True
    cliente.post(f"/operaciones/{op.id}/aprobar")
    assert cliente.post(f"/operaciones/{op.id}/reanudar").status_code == 502
    flujo.falla_al_reanudar = False
    r = cliente.post(f"/operaciones/{op.id}/reanudar")
    assert r.status_code == 200 and flujo.reanudados == [op.thread_id]


def test_reanudar_una_propuesta_que_quedo_sin_decidir_porque_belo_estaba_caido(entorno, crear_operacion):
    cliente, _, flujo = entorno
    op = crear_operacion()                       # sigue en 'propuesta'
    r = cliente.post(f"/operaciones/{op.id}/reanudar")
    assert r.status_code == 200 and flujo.reanudados == [op.thread_id]


def test_reanudar_un_flujo_que_no_existe_da_404(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    op = crear_operacion(thread_id="hilo-inexistente")
    decidir(op.id, "requiere_aprobacion")
    assert cliente.post(f"/operaciones/{op.id}/aprobar").status_code == 200   # la decisión queda igual
    assert cliente.post(f"/operaciones/{op.id}/reanudar").status_code == 404


@pytest.mark.parametrize(("respuesta", "estado"), [
    ({"encontrada": True, "estado": "completada", "resultado": {"referencia_externa": "belo_9"}}, "ejecutada"),
    ({"encontrada": False}, "fallida"),
])
def test_reconciliar_resuelve_y_reanuda_el_flujo(crear_operacion, decidir, monkeypatch, respuesta, estado):
    op = _desconocida(crear_operacion, decidir)
    belo, flujo = BeloConConsulta(respuesta), FlujoFalso()
    monkeypatch.setattr(deps, "obtener_cliente_belo", lambda: belo)
    app.dependency_overrides[OBTENER_BELO_ORIGINAL] = lambda: belo
    app.dependency_overrides[OBTENER_FLUJO_ORIGINAL] = lambda: flujo
    try:
        with TestClient(app) as cliente:
            r = cliente.post(f"/operaciones/{op.id}/reconciliar")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200 and r.json()["estado"] == estado
    assert flujo.reanudados == [op.thread_id]


def test_reconciliar_sin_respuesta_concluyente_no_reanuda(crear_operacion, decidir, monkeypatch):
    op = _desconocida(crear_operacion, decidir)
    belo, flujo = BeloConConsulta({"encontrada": True, "estado": "procesando"}), FlujoFalso()
    monkeypatch.setattr(deps, "obtener_cliente_belo", lambda: belo)
    app.dependency_overrides[OBTENER_BELO_ORIGINAL] = lambda: belo
    app.dependency_overrides[OBTENER_FLUJO_ORIGINAL] = lambda: flujo
    try:
        with TestClient(app) as cliente:
            r = cliente.post(f"/operaciones/{op.id}/reconciliar")
    finally:
        app.dependency_overrides.clear()
    assert r.json()["estado"] == "desconocida" and flujo.reanudados == []


def test_decision_invalida_da_422(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    assert cliente.post(f"/operaciones/{op.id}/aprobar", json={"aprobado_por": ""}).status_code == 422


def test_reconciliar_sin_soporte_del_simulador_da_501_y_404_si_no_existe(entorno, crear_operacion):
    cliente, _, _ = entorno
    assert cliente.post("/operaciones/no-existe/reconciliar").status_code == 404
    assert cliente.post(f"/operaciones/{crear_operacion().id}/reconciliar").status_code == 501


# ---------------------------------------------------------------- consultas


def test_saldos_y_belo_caido(entorno):
    cliente, belo, _ = entorno
    assert cliente.get("/saldos").json()[0] == {"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "150.00"}
    belo.caido = True
    r = cliente.get("/saldos")
    assert r.status_code == 503


def test_cotizacion_sigue_la_moneda_del_mandato(entorno):
    cliente, _, _ = entorno
    c = cliente.get("/cotizacion").json()
    assert (c["par"], c["tasa"], c["fuente"], c["confiable"]) == ("USD-ARS", "1729.00", "api", True)
    colombia = {"moneda_local": "COP", "pagos": {"comercios_permitidos": ["internet"],
                "gastos_fijos": [{"comercio": "internet", "monto": "90000", "moneda": "COP"}]}}
    assert cliente.put("/reglas", json=colombia).status_code == 200
    assert cliente.get("/cotizacion").json()["par"] == "USD-COP"


def test_reglas_ver_y_cambiar(entorno):
    cliente, _, _ = entorno
    reglas = cliente.get("/reglas").json()
    assert "ahorro_maximo" not in reglas["ingresos"]   # el ahorro lo propone el agente de reparto
    reglas["ingresos"]["obligaciones"][0]["porcentaje"] = "15"
    assert cliente.put("/reglas", json=reglas).status_code == 200
    assert cliente.get("/reglas").json()["ingresos"]["obligaciones"][0]["porcentaje"] == "15"


@pytest.mark.parametrize("cambio", [
    {"moneda_local": "COP"},                                                  # gastos en ARS con mandato en COP
    {"ingresos": {"porcentaje_impuestos": "120"}},
    {"seguridad": {"saldo_minimo": [{"monto": "-5", "moneda": "USD"}]}},
])
def test_reglas_incoherentes_dan_422_y_no_se_guardan(entorno, cambio):
    cliente, _, _ = entorno
    antes = cliente.get("/reglas").json()
    assert cliente.put("/reglas", json={**antes, **cambio}).status_code == 422
    assert cliente.get("/reglas").json() == antes


def test_bitacora(entorno, crear_operacion):
    cliente, _, _ = entorno
    op = crear_operacion()
    eventos = cliente.get(f"/bitacora?operacion_id={op.id}").json()
    assert eventos[0]["tipo"] == "propuesta_creada"


# ---------------------------------------------------------------- demo


def test_llega_un_ingreso(entorno):
    cliente, belo, flujo = entorno
    r = cliente.post("/demo/ingreso", json={"cliente": "Estudio Norte", "monto": "1000.00"})
    assert r.status_code == 200
    datos = r.json()
    assert datos["thread_id"] == "hilo-demo" and datos["flujo_provisional"] is False
    assert belo.usd == Decimal("1150.00")
    assert obtener_ingreso(datos["ingreso_id"]).monto == Decimal(1000)
    assert flujo.eventos[0] == {"tipo": "ingreso", "ingreso_id": datos["ingreso_id"], "cliente": "Estudio Norte",
                                "monto": "1000.00", "moneda": "USD", "descripcion": "Depósito en Belo (USDT)"}
    assert obtener_ingreso(datos["ingreso_id"]).referencia_externa == "dep-1"   # mismo camino que Belo real


def test_si_el_flujo_falla_el_ingreso_queda_y_se_reprocesa_sin_volver_a_acreditar(entorno):
    cliente, belo, flujo = entorno
    flujo.falla_al_iniciar = True
    r = cliente.post("/demo/ingreso", json={"cliente": "Estudio Norte", "monto": "1000"})
    assert r.status_code == 200
    datos = r.json()
    assert datos["thread_id"] is None and "procesar" in datos["aviso"]
    assert any(e.tipo == "error" for e in listar_eventos(operacion_id=datos["ingreso_id"]))
    flujo.falla_al_iniciar = False
    r = cliente.post(f"/demo/ingreso/{datos['ingreso_id']}/procesar")
    assert r.json()["thread_id"] == "hilo-demo" and r.json()["aviso"] is None
    assert belo.usd == Decimal("1150.00")                      # se acreditó una sola vez
    assert len(flujo.eventos) == 2 and flujo.eventos[0] == flujo.eventos[1]


def test_procesar_un_ingreso_inexistente_da_404(entorno):
    cliente, _, _ = entorno
    assert cliente.post("/demo/ingreso/no-existe/procesar").status_code == 404


@pytest.mark.parametrize("monto", ["0.004", "0", "-10", "abc", 1000.5])
def test_ingreso_invalido_da_422_y_no_mueve_saldos(entorno, monto):
    cliente, belo, flujo = entorno
    r = cliente.post("/demo/ingreso", json={"cliente": "x", "monto": monto})
    assert r.status_code == 422
    assert belo.usd == Decimal("150.00") and flujo.eventos == []


def test_ingreso_en_moneda_no_soportada_da_400_sin_registrar(entorno, monkeypatch):
    monkeypatch.setenv("BELO_MONEDAS_INGRESO", "USD")   # el equipo limitó los cobros a dólares
    cliente, belo, flujo = entorno
    r = cliente.post("/demo/ingreso", json={"cliente": "x", "monto": "1000", "moneda": "ARS"})
    assert r.status_code == 400
    assert flujo.eventos == [] and belo.usd == Decimal("150.00")


def test_reiniciar_vacia_todo(entorno, crear_operacion):
    cliente, belo, _ = entorno
    cliente.post("/demo/ingreso", json={"cliente": "x", "monto": "1000"})
    crear_operacion()
    cliente.put("/reglas", json={**cliente.get("/reglas").json(), "ingresos": {"obligaciones": [], "bolsillos": []}})
    assert cliente.post("/demo/reiniciar").json() == {"ok": True, "flujos_borrados": 3, "saldos_reiniciados": True}
    assert listar_operaciones() == [] and belo.reiniciado == 1
    # Con el simulador, la demo vuelve a arrancar con sus apartados de ejemplo.
    ingresos = cliente.get("/reglas").json()["ingresos"]
    assert [(o["nombre"], o["porcentaje"]) for o in ingresos["obligaciones"]] == [("Impuestos", "20")]
    assert [b["nombre"] for b in ingresos["bolsillos"]] == ["Ahorro"]


def test_cobro_de_tarjeta_sin_soporte_da_501(entorno):
    cliente, _, _ = entorno
    assert cliente.post("/demo/cobro-tarjeta", json={"comercio": "streaming_plus", "monto": "29.97"}).status_code == 501


def test_la_api_usa_el_grafo_real():
    from backend.agentes import grafo

    flujo = OBTENER_FLUJO_ORIGINAL()
    assert isinstance(flujo, deps.FlujoGrafo) and flujo.provisional is False
    assert flujo._grafo is grafo
    assert all(callable(getattr(grafo, f)) for f in ("iniciar_flujo", "reanudar_flujo", "estado_flujo", "obtener_grafo"))
    assert grafo.FlujoNoEncontrado.__name__ == "FlujoNoEncontrado"   # la API la reconoce por nombre


# ---------------------------------------------------------------- flujos


def _pausa(fase, *ops, terminado=False, ids=None):
    return {"thread_id": "t", "terminado": terminado,
            "esperando": [] if terminado else [{"fase": fase, "pendientes": [
                {"op_id": o.id, "tipo": o.tipo.value, "estado": "requiere_aprobacion"} for o in ops]}],
            "ids_operaciones": ids if ids is not None else [o.id for o in ops], "plan": {"fuente": "respaldo"}}


def test_flujo_esperando_a_la_persona(entorno, crear_operacion, decidir):
    cliente, _, flujo = entorno
    alquiler = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(350000), moneda="ARS",
                               origen="cuenta_ars", destino="comercio:alquiler")
    decidir(alquiler.id, "requiere_aprobacion")
    flujo.estados["t"] = _pausa("pagos", alquiler)
    r = cliente.get("/flujos/t").json()
    assert (r["terminado"], r["fase"], r["esperando"]) == (False, "pagos", "persona")
    assert r["pendientes"][0]["operacion"]["id"] == alquiler.id and r["pendientes"][0]["espera"] == "persona"
    assert r["plan"] == {"fuente": "respaldo"}


def test_flujo_relee_los_estados_de_la_base(entorno, crear_operacion, decidir):
    cliente, _, flujo = entorno
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    flujo.estados["t"] = _pausa("ingresos", op)          # la pausa quedó con 'requiere_aprobacion'
    cliente.post(f"/operaciones/{op.id}/rechazar")
    r = cliente.get("/flujos/t").json()
    assert r["pendientes"] == [] and r["esperando"] == "reanudar"
    assert r["operaciones"][0]["estado"] == "rechazada"


@pytest.mark.parametrize(("estado", "espera"), [("propuesta", "belo"), ("aprobada", "belo")])
def test_flujo_esperando_a_belo(entorno, crear_operacion, decidir, estado, espera):
    cliente, _, flujo = entorno
    op = crear_operacion()
    if estado == "aprobada":
        decidir(op.id, "auto")
    flujo.estados["t"] = _pausa("ingresos", op)
    assert cliente.get("/flujos/t").json()["esperando"] == espera


def test_flujo_terminado_y_operaciones_borradas_no_rompen(entorno, crear_operacion):
    cliente, _, flujo = entorno
    op = crear_operacion()
    flujo.estados["t"] = _pausa("pagos", op, terminado=True, ids=[op.id, "borrada-al-reiniciar"])
    r = cliente.get("/flujos/t").json()
    assert r["terminado"] is True and r["esperando"] is None and [o["id"] for o in r["operaciones"]] == [op.id]


def test_flujo_inexistente_da_404(entorno):
    cliente, _, _ = entorno
    assert cliente.get("/flujos/no-existe").status_code == 404


def test_sin_grafo_el_flujo_provisional_da_404():
    with pytest.raises(LookupError) as error:
        deps.FlujoProvisional().estado("x")
    assert deps.es_flujo_no_encontrado(error.value)


def test_reiniciar_borra_todos_los_checkpoints_con_la_api_publica():
    from types import SimpleNamespace

    class Checkpointer:
        def __init__(self):
            self.hilos = {"a": 3, "b": 1}

        def list(self, _config):
            for hilo, n in self.hilos.items():
                for _ in range(n):
                    yield SimpleNamespace(config={"configurable": {"thread_id": hilo}})

        def delete_thread(self, hilo):
            self.hilos.pop(hilo)

    cp = Checkpointer()
    modulo = SimpleNamespace(obtener_grafo=lambda: SimpleNamespace(checkpointer=cp))
    assert deps.FlujoGrafo(modulo).reiniciar() == 2 and cp.hilos == {}


def test_simular_fallas_en_la_demo(entorno):
    cliente, belo, _ = entorno
    assert cliente.post("/demo/fallas", json={"modo": "timeout_despues"}).status_code == 501   # BeloFalso no lo tiene
    belo.configurar_fallas = lambda modo: setattr(belo, "falla", modo)
    assert cliente.post("/demo/fallas", json={"modo": "timeout_despues"}).json() == {"ok": True, "modo": "timeout_despues"}
    assert belo.falla == "timeout_despues"
    assert cliente.post("/demo/fallas", json={"modo": None}).json()["modo"] is None
    assert cliente.post("/demo/fallas", json={"modo": "explotar"}).status_code == 422


# ---------------------------------------------------------------- explicaciones


def test_explicacion_de_un_ingreso_y_de_una_operacion(entorno, crear_operacion, decidir):
    cliente, _, _ = entorno
    ingreso_id = cliente.post("/demo/ingreso", json={"cliente": "Estudio Norte", "monto": "1000.00"}).json()["ingreso_id"]
    impuestos = crear_operacion(thread_id=f"ingreso_{ingreso_id}", ingreso_id=ingreso_id)
    decidir(impuestos.id, "auto")
    e = cliente.get(f"/explicaciones/ingreso/{ingreso_id}?ia=false").json()
    assert e["titulo"] == "Llegaron 1.000 USD de Estudio Norte" and e["fuente_frases"] == "plantilla"
    assert [v["tipo"] for v in e["visuales"]][:2] == ["reparto", "decision"]
    assert e["visuales"][0]["partes"][0]["monto"] == "200.00"
    o = cliente.get(f"/explicaciones/operacion/{impuestos.id}?ia=false").json()
    assert o["titulo"] == "Impuestos: 200 USD" and impuestos.id in o["frases"]


def test_explicaciones_de_algo_que_no_existe_dan_404(entorno):
    cliente, _, _ = entorno
    assert cliente.get("/explicaciones/ingreso/no-existe").status_code == 404
    assert cliente.get("/explicaciones/operacion/no-existe").status_code == 404


# ---------------------------------------------------------------- configuración


@pytest.mark.parametrize(("valor", "esperado"), [
    (None, ["http://localhost:5173"]),
    ("http://localhost:3000, https://demo.ejemplo.com/", ["http://localhost:3000", "https://demo.ejemplo.com"]),
    ("*", ["http://localhost:5173"]),                                   # nunca abierto a cualquier sitio
    ("*,http://localhost:3000", ["http://localhost:3000"]),
    ("javascript:alert(1)", ["http://localhost:5173"]),
])
def test_origenes_cors_desde_el_entorno(monkeypatch, valor, esperado):
    from backend.app import origenes_cors

    if valor is None:
        monkeypatch.delenv("CORS_ORIGENES", raising=False)
    else:
        monkeypatch.setenv("CORS_ORIGENES", valor)
    assert origenes_cors() == esperado
