"""Pruebas del grafo (planificador → ingresos → decidir → ejecutar → esperar → pagos → …).

Recorren el camino real: la API registra el ingreso (``registrar_ingreso``), el grafo propone,
el núcleo decide con su propio contexto, la persona aprueba con ``aprobar_operacion`` (como lo
hará la API) y el ejecutor llama a un Belo falso que lleva la cuenta de cada movimiento.
"""

import sqlite3
import threading
from decimal import Decimal
from typing import ClassVar

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import ValidationError

import backend.belo as paquete_belo
from backend.agentes.ejecutor import argumentos_belo, ejecutar_aprobadas
from backend.agentes.grafo import (
    FlujoNoEncontrado,
    construir_grafo,
    estado_flujo,
    iniciar_flujo,
    reanudar_flujo,
)
from backend.agentes.planificador import DecisionLLM, PlanLLM
from backend.belo import ErrorBeloNoDisponible
from backend.core.bitacora import listar_eventos
from backend.core.decision import (
    aprobar_operacion,
    decidir_operacion,
    rechazar_operacion,
)
from backend.core.ingresos import registrar_ingreso
from backend.core.modelos import (
    Agente,
    EstadoOperacion,
    GastoFijo,
    Moneda,
    Operacion,
    Reglas,
    ReglasPagos,
    TipoOperacion,
)
from backend.core.operaciones import (
    guardar_operacion,
    listar_operaciones,
    obtener_operacion,
)
from backend.core.reconciliacion import reconciliar
from backend.core.reglas import guardar_reglas

E = EstadoOperacion
DOS = Decimal("0.01")


# ---------------------------------------------------------------- Belo falso con escrituras


class BeloDemo:
    """Belo con saldos que cambian, idempotencia por clave y fallas a pedido.

    ``aplicadas[clave]`` cuenta cuántas veces se MOVIÓ dinero con esa clave: debe ser 1.
    ``sin`` = métodos que este Belo todavía no tiene (como el simulador de hoy).
    """

    MONEDAS: ClassVar[dict[str, str]] = {
        "cuenta_usd": "USD", "cuenta_ars": "ARS", "rendimiento_usdc": "USDC", "reserva_impuestos": "USD",
    }

    def __init__(self, usd="1150.00", ars="80000.00", tasa="1150.00", sin=()):
        self.cuentas = {
            "cuenta_usd": Decimal(usd), "cuenta_ars": Decimal(ars),
            "rendimiento_usdc": Decimal("500.00"), "reserva_impuestos": Decimal("0.00"),
        }
        self.tasa = Decimal(tasa)
        self.sin = set(sin)
        self.fallas: dict[str, str] = {}  # método -> "timeout_despues"
        self.resultados: dict[str, dict] = {}
        self.aplicadas: dict[str, int] = {}
        self.pagos: list[tuple[str, str]] = []

    def __getattribute__(self, nombre):
        if nombre in object.__getattribute__(self, "sin"):
            raise AttributeError(nombre)
        return object.__getattribute__(self, nombre)

    # lecturas
    def obtener_saldos(self):
        return [{"cuenta": c, "moneda": self.MONEDAS[c], "disponible": str(v)} for c, v in self.cuentas.items()]

    def obtener_cotizacion(self, de, a):
        return {"de": de, "a": a, "tasa": str(self.tasa), "fuente": "api", "fecha": "2026-11-28T12:00:00Z"}

    def consultar_operacion(self, clave):
        if clave in self.resultados:
            return {"encontrada": True, "estado": "completada", "resultado": self.resultados[clave]}
        return {"encontrada": False}

    # escrituras
    def _una_vez(self, metodo: str, clave: str, aplicar) -> dict:
        if clave in self.resultados:
            return self.resultados[clave]
        resultado = aplicar()
        if resultado["ok"]:
            self.resultados[clave] = resultado
            self.aplicadas[clave] = self.aplicadas.get(clave, 0) + 1
        if self.fallas.pop(metodo, None) == "timeout_despues":
            raise ErrorBeloNoDisponible("timeout después de procesar")
        return resultado

    def _mover(self, origen, destino, monto: Decimal, recibido: Decimal | None = None) -> dict:
        if self.cuentas[origen] < monto:
            return {"ok": False, "error": "saldo_insuficiente"}
        self.cuentas[origen] -= monto
        if destino is not None:
            self.cuentas[destino] += monto if recibido is None else recibido
        return {"ok": True, "referencia_externa": f"belo_{len(self.resultados) + 1}"}

    def mover_entre_cuentas(self, origen, destino, monto, moneda, clave):
        return self._una_vez("mover_entre_cuentas", clave, lambda: self._mover(origen, destino, Decimal(monto)))

    def mover_a_rendimiento(self, monto, moneda, clave):
        return self._una_vez("mover_a_rendimiento", clave,
                             lambda: self._mover("cuenta_usd", "rendimiento_usdc", Decimal(monto)))

    def convertir_moneda(self, de, a, monto, clave):
        valor = Decimal(monto)
        recibido = (valor * self.tasa).quantize(DOS)
        return self._una_vez("convertir_moneda", clave,
                             lambda: self._mover("cuenta_usd", "cuenta_ars", valor, recibido))

    def enviar_pago(self, destino, monto, moneda, concepto, clave):
        def aplicar():
            resultado = self._mover(f"cuenta_{moneda.lower()}", None, Decimal(monto))
            if resultado["ok"]:
                self.pagos.append((destino, monto))
            return resultado

        return self._una_vez("enviar_pago", clave, aplicar)

    def veces(self, op_id: str) -> int:
        return self.aplicadas.get(obtener_operacion(op_id).clave_idempotencia, 0)


@pytest.fixture
def belo(monkeypatch):
    """El Belo que ven todos (agentes, motor y ejecutor). Devuelve una función para cambiarlo."""

    def _usar(cliente):
        monkeypatch.setattr(paquete_belo, "_instancia", cliente)
        return cliente

    _usar(BeloDemo())
    return _usar


@pytest.fixture
def grafo():
    return construir_grafo(InMemorySaver(), usar_llm_del_entorno=False)


# ---------------------------------------------------------------- utilidades


def evento(monto="1000.00") -> dict:
    ingreso = registrar_ingreso(monto, "USD", "Estudio Norte (EE.UU.)")
    return {"tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente,
            "monto": str(ingreso.monto), "moneda": "USD"}


def del_agente(agente: Agente) -> list[Operacion]:
    return [op for op in listar_operaciones(limite=1000) if op.agente == agente]


def por_tipo(agente: Agente) -> dict:
    return {op.tipo: op for op in del_agente(agente)}


def pago_a(comercio: str) -> Operacion:
    return next(op for op in del_agente(Agente.PAGOS) if op.destino == f"comercio:{comercio}")


def estados(ops) -> set:
    return {op.estado for op in ops}


# ---------------------------------------------------------------- historia de la demo


def test_ingreso_de_1000_usd_de_punta_a_punta(belo, grafo):
    cliente = belo(BeloDemo())
    hilo = iniciar_flujo(evento(), grafo)

    ingresos = por_tipo(Agente.INGRESOS)
    assert {t: op.estado for t, op in ingresos.items()} == {
        TipoOperacion.SEPARAR_IMPUESTOS: E.EJECUTADA,
        TipoOperacion.AHORRO_RENDIMIENTO: E.EJECUTADA,
        TipoOperacion.CONVERSION: E.EJECUTADA,
    }
    alquiler = pago_a("alquiler")
    assert alquiler.estado == E.REQUIERE_APROBACION  # supera el límite: no bloqueado por saldo
    otros = [op for op in del_agente(Agente.PAGOS) if op.id != alquiler.id]
    assert len(otros) == 4 and estados(otros) == {E.EJECUTADA}

    pausa = estado_flujo(hilo, grafo)
    assert not pausa["terminado"]
    assert pausa["esperando"] == [{
        "fase": "pagos",
        "pendientes": [{"op_id": alquiler.id, "tipo": "pago", "estado": "requiere_aprobacion"}],
    }]

    aprobar_operacion(alquiler.id, aprobado_por="valentina")
    reanudar_flujo(hilo, grafo)

    assert estados(listar_operaciones(limite=1000)) == {E.EJECUTADA}
    assert estado_flujo(hilo, grafo)["terminado"]
    assert all(cliente.veces(op.id) == 1 for op in listar_operaciones(limite=1000))
    assert cliente.cuentas["cuenta_ars"] == Decimal("1.50")  # 80.000 + 325.001,50 − 405.000


def test_rechazar_el_alquiler_termina_el_flujo_sin_pagarlo(belo, grafo):
    cliente = belo(BeloDemo())
    hilo = iniciar_flujo(evento(), grafo)
    alquiler = pago_a("alquiler")

    rechazar_operacion(alquiler.id, aprobado_por="valentina")
    reanudar_flujo(hilo, grafo)

    assert obtener_operacion(alquiler.id).estado == E.RECHAZADA
    assert estado_flujo(hilo, grafo)["terminado"]
    assert ("comercio:alquiler", "350000.00") not in cliente.pagos


def test_reanudar_sin_que_la_persona_decida_vuelve_a_pausar_sin_repetir_nada(belo, grafo):
    cliente = belo(BeloDemo())
    hilo = iniciar_flujo(evento(), grafo)
    antes = dict(cliente.aplicadas)

    reanudar_flujo(hilo, grafo)
    reanudar_flujo(hilo, grafo)

    assert pago_a("alquiler").estado == E.REQUIERE_APROBACION
    assert cliente.aplicadas == antes
    assert not estado_flujo(hilo, grafo)["terminado"]


# ---------------------------------------------------------------- pagos espera a ingresos


def test_pagos_no_corre_hasta_que_belo_ejecute_la_conversion(belo, grafo):
    # Hoy el simulador no tiene convertir_moneda: la conversión queda aprobada y el flujo espera.
    cliente = belo(BeloDemo(sin={"convertir_moneda"}))
    hilo = iniciar_flujo(evento(), grafo)

    conversion = por_tipo(Agente.INGRESOS)[TipoOperacion.CONVERSION]
    assert conversion.estado == E.APROBADA
    assert del_agente(Agente.PAGOS) == []  # si corriera ahora, el alquiler quedaría bloqueado por saldo
    assert estado_flujo(hilo, grafo)["esperando"][0]["fase"] == "ingresos"
    avisos = [e.mensaje for e in listar_eventos(operacion_id=conversion.id) if e.tipo == "aviso"]
    assert any("convertir_moneda" in a and "sigue aprobada" in a for a in avisos)

    cliente.sin.clear()  # Belo ya puede convertir
    reanudar_flujo(hilo, grafo)

    assert obtener_operacion(conversion.id).estado == E.EJECUTADA
    assert pago_a("alquiler").estado == E.REQUIERE_APROBACION


def test_pagos_espera_la_aprobacion_de_lo_que_pide_ingresos(belo, grafo):
    # cuenta_usd vacía + 100 USD: impuestos y ahorro romperían el colchón → piden aprobación.
    belo(BeloDemo(usd="100.00"))
    hilo = iniciar_flujo(evento("100.00"), grafo)

    ingresos = del_agente(Agente.INGRESOS)
    assert estados(ingresos) == {E.REQUIERE_APROBACION}
    assert del_agente(Agente.PAGOS) == []

    aprobar_operacion(ingresos[0].id, aprobado_por="valentina")
    reanudar_flujo(hilo, grafo)
    assert del_agente(Agente.PAGOS) == []  # todavía falta decidir el otro

    aprobar_operacion(ingresos[1].id, aprobado_por="valentina")
    reanudar_flujo(hilo, grafo)
    assert estados(del_agente(Agente.INGRESOS)) == {E.EJECUTADA}
    assert del_agente(Agente.PAGOS) != []


def test_un_timeout_en_la_conversion_espera_la_reconciliacion_antes_de_pagar(belo, grafo):
    cliente = belo(BeloDemo())
    cliente.fallas["convertir_moneda"] = "timeout_despues"
    hilo = iniciar_flujo(evento(), grafo)

    conversion = por_tipo(Agente.INGRESOS)[TipoOperacion.CONVERSION]
    assert conversion.estado == E.DESCONOCIDA
    assert del_agente(Agente.PAGOS) == []

    reanudar_flujo(hilo, grafo)  # sin reconciliar: sigue esperando y NO reintenta
    assert obtener_operacion(conversion.id).estado == E.DESCONOCIDA

    assert reconciliar(conversion.id, cliente).estado == E.EJECUTADA
    reanudar_flujo(hilo, grafo)

    assert cliente.veces(conversion.id) == 1
    assert pago_a("alquiler").estado == E.REQUIERE_APROBACION


def test_si_belo_esta_caido_al_decidir_el_flujo_espera_y_se_retoma(belo, grafo):
    class BeloCaido(BeloDemo):
        caido = False

        def obtener_saldos(self):
            if self.caido:
                raise ErrorBeloNoDisponible("timeout")
            return super().obtener_saldos()

    cliente = belo(BeloCaido())
    ev = evento()
    # Las propuestas se crean con Belo arriba; se cae justo antes de decidir.
    original = decidir_operacion

    def decidir_con_caida(op_id, belo=None):
        cliente.caido = True
        return original(op_id, belo=belo)

    import backend.agentes.grafo as modulo

    with pytest.MonkeyPatch.context() as parche:
        parche.setattr(modulo, "decidir_operacion", decidir_con_caida)
        hilo = iniciar_flujo(ev, grafo)
    assert estados(del_agente(Agente.INGRESOS)) == {E.PROPUESTA}
    assert del_agente(Agente.PAGOS) == []

    cliente.caido = False
    reanudar_flujo(hilo, grafo)
    assert estados(del_agente(Agente.INGRESOS)) == {E.EJECUTADA}


# ---------------------------------------------------------------- reanudar: una sola ejecución


def test_reanudar_desde_otro_proceso_con_checkpoints_en_sqlite_no_duplica_el_pago(belo, tmp_path):
    cliente = belo(BeloDemo())
    ruta = tmp_path / "checkpoints.sqlite"
    primero = construir_grafo(SqliteSaver(sqlite3.connect(ruta, check_same_thread=False)), usar_llm_del_entorno=False)
    hilo = iniciar_flujo(evento(), primero)
    alquiler = pago_a("alquiler")
    aprobar_operacion(alquiler.id, aprobado_por="valentina")

    # "Se reinicia el servidor": otro grafo, otra conexión, mismo archivo.
    segundo = construir_grafo(SqliteSaver(sqlite3.connect(ruta, check_same_thread=False)), usar_llm_del_entorno=False)
    reanudar_flujo(hilo, segundo)
    reanudar_flujo(hilo, segundo)

    assert obtener_operacion(alquiler.id).estado == E.EJECUTADA
    assert cliente.veces(alquiler.id) == 1
    assert cliente.pagos.count(("comercio:alquiler", "350000.00")) == 1
    assert estado_flujo(hilo, segundo)["terminado"]


def test_dos_reanudaciones_simultaneas_pagan_el_alquiler_una_vez(belo, grafo):
    cliente = belo(BeloDemo())
    hilo = iniciar_flujo(evento(), grafo)
    alquiler = pago_a("alquiler")
    aprobar_operacion(alquiler.id, aprobado_por="valentina")

    barrera, fallas = threading.Barrier(3), []

    def reanudar():
        barrera.wait()
        try:
            reanudar_flujo(hilo, grafo)
        except Exception as error:  # noqa: BLE001 - se informa abajo
            fallas.append(error)

    hilos = [threading.Thread(target=reanudar) for _ in range(3)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert fallas == []
    assert cliente.veces(alquiler.id) == 1
    assert cliente.pagos.count(("comercio:alquiler", "350000.00")) == 1


def test_reanudar_un_flujo_terminado_no_hace_nada(belo, grafo):
    cliente = belo(BeloDemo(ars="500000.00"))  # alcanza sin convertir
    guardar_reglas(Reglas(pagos=ReglasPagos(gastos_fijos=[
        GastoFijo(comercio="internet", monto=Decimal(25000), moneda=Moneda.ARS),
    ])))
    hilo = iniciar_flujo(evento(), grafo)
    assert estado_flujo(hilo, grafo)["terminado"]
    antes = dict(cliente.aplicadas)
    reanudar_flujo(hilo, grafo)
    assert cliente.aplicadas == antes


def test_reanudar_un_flujo_que_no_existe(grafo):
    with pytest.raises(FlujoNoEncontrado):
        reanudar_flujo("no-existe", grafo)


def test_un_evento_invalido_no_crea_flujo(belo, grafo):
    with pytest.raises(ValidationError):
        iniciar_flujo({"tipo": "ingreso", "monto": 1000.0, "moneda": "USD"}, grafo)
    assert listar_operaciones() == []


# ---------------------------------------------------------------- avisos visibles para la persona


def test_los_avisos_del_planificador_llegan_a_la_bitacora(belo):
    class LLMFalso:
        def with_structured_output(self, _esquema):
            return self

        def invoke(self, _mensajes):
            return PlanLLM(
                porcentaje_ahorro=DecisionLLM(valor="99", razon="Ahorra todo"),
                monto_conversion_usd=DecisionLLM(valor=None, razon=""),
                orden_pagos=[], resumen="Mes raro",
            )

    grafo = construir_grafo(InMemorySaver(), llm=LLMFalso())
    iniciar_flujo(evento(), grafo)

    impuestos = por_tipo(Agente.INGRESOS)[TipoOperacion.SEPARAR_IMPUESTOS]
    avisos = [e.mensaje for e in listar_eventos(operacion_id=impuestos.id) if e.tipo == "aviso"]
    assert any(a.startswith("planificador:") and "ahorro inválido" in a for a in avisos)


def test_los_avisos_de_pagos_llegan_a_la_bitacora(belo, grafo):
    # Un gasto fijo en USDC no tiene cuenta para pagar: pagos lo avisa y Valentina lo ve.
    reglas = Reglas()
    reglas.pagos.comercios_permitidos.append("nube")
    reglas.pagos.gastos_fijos.append(GastoFijo(comercio="nube", monto=Decimal(5), moneda=Moneda.USDC))
    guardar_reglas(Reglas.model_validate(reglas.model_dump()))
    iniciar_flujo(evento(), grafo)

    primer_pago = del_agente(Agente.PAGOS)
    eventos = [e.mensaje for op in primer_pago for e in listar_eventos(operacion_id=op.id) if e.tipo == "aviso"]
    assert any("pagos:" in m and "nube" in m and "USDC" in m for m in eventos)


# ---------------------------------------------------------------- ejecutor


def test_el_ejecutor_usa_el_metodo_y_la_clave_de_cada_tipo():
    def op(**datos):
        base = {"thread_id": "h", "agente": "ingresos", "monto": Decimal("10.00"), "moneda": "USD",
                "origen": "cuenta_usd", "motivo": "m", "ingreso_id": "ing-1"}
        return Operacion(**{**base, **datos})

    assert argumentos_belo(op(tipo="separar_impuestos", destino="reserva_impuestos")) == (
        "cuenta_usd", "reserva_impuestos", "10.00", "USD", "separar_impuestos_ing-1")
    assert argumentos_belo(op(tipo="ahorro_rendimiento", destino="rendimiento_usdc")) == (
        "10.00", "USD", "ahorro_rendimiento_ing-1")
    assert argumentos_belo(op(tipo="conversion", destino="cuenta_ars", moneda_destino="ARS")) == (
        "USD", "ARS", "10.00", "conversion_ing-1")
    pago = op(tipo="pago", agente="pagos", destino="comercio:adobe", ingreso_id=None)
    assert argumentos_belo(pago) == ("comercio:adobe", "10.00", "USD", "m", pago.clave_idempotencia)
    tarjeta = op(tipo="congelar_tarjeta", agente="riesgo", destino="tarjeta:tj_01", ingreso_id=None)
    assert argumentos_belo(tarjeta) == ("tj_01", "m", tarjeta.clave_idempotencia)


def test_el_ejecutor_no_toca_lo_que_no_esta_aprobado(belo):
    cliente = belo(BeloDemo())
    op = guardar_operacion(Operacion(
        thread_id="h", agente="pagos", tipo="pago", monto=Decimal("9.99"), moneda="USD",
        origen="cuenta_usd", destino="comercio:streaming_plus", motivo="m",
    ))
    assert ejecutar_aprobadas([op.id], cliente) == []
    assert obtener_operacion(op.id).estado == E.PROPUESTA
    assert cliente.resultados == {}


def test_un_error_inesperado_de_belo_deja_la_operacion_por_verificar_y_sigue(belo):
    class BeloRoto(BeloDemo):
        def enviar_pago(self, *args):
            raise RuntimeError("se rompió algo")

    cliente = belo(BeloRoto())
    ops = []
    for comercio, monto in (("streaming_plus", "9.99"), ("adobe", "22.99")):
        op = guardar_operacion(Operacion(
            thread_id="h", agente="pagos", tipo="pago", monto=Decimal(monto), moneda="USD",
            origen="cuenta_usd", destino=f"comercio:{comercio}", motivo="m",
        ))
        decidir_operacion(op.id, belo=cliente)
        ops.append(op)

    avisos = ejecutar_aprobadas([op.id for op in ops], cliente)
    assert [obtener_operacion(op.id).estado for op in ops] == [E.DESCONOCIDA, E.DESCONOCIDA]
    assert len(avisos) == 2


def test_reintentar_el_mismo_ingreso_retoma_su_flujo_sin_abrir_otro(belo, grafo):
    belo(BeloDemo())
    ev = evento()
    hilo = iniciar_flujo(ev, grafo)
    antes = {op.id for op in del_agente(Agente.INGRESOS) + del_agente(Agente.PAGOS)}
    assert iniciar_flujo(ev, grafo) == hilo == f"ingreso_{ev['ingreso_id']}"
    despues = {op.id for op in del_agente(Agente.INGRESOS) + del_agente(Agente.PAGOS)}
    assert despues == antes                       # ni propuestas nuevas ni pagos con otras claves
    aprobar_operacion(pago_a("alquiler").id, aprobado_por="valentina")
    reanudar_flujo(hilo, grafo)
    assert estado_flujo(hilo, grafo)["terminado"] is True
    assert iniciar_flujo(ev, grafo) == hilo       # terminado: no hace nada
