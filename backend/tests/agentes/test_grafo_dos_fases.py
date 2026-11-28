"""El grafo con Belo en dos fases (simulador real y ejecutor nuevo).

- ``esperando_persona`` (mover impuestos y ahorro a su alcancía) NO frena el flujo.
- Al final, el reparto del sobrante espera a que la persona apruebe, ajuste o rechace.
- ``esperando_confirmacion`` de la conversión SÍ frena los pagos: sin pesos, el alquiler
  quedaría bloqueado por saldo.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import backend.belo as paquete_belo
from backend.agentes.grafo import (
    construir_grafo,
    estado_flujo,
    iniciar_flujo,
    reanudar_flujo,
    responder_reparto,
)
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core.ingresos import registrar_ingreso
from backend.core.maquina_estados import transicionar
from backend.core.modelos import (
    Agente,
    EstadoOperacion,
    Reglas,
    ReglasPagos,
    TipoOperacion,
)
from backend.core.operaciones import listar_operaciones
from backend.core.reglas import guardar_reglas

E = EstadoOperacion


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setenv("PERMITIR_COTIZACION_RESPALDO", "true")   # tasa fija 1150, sin red
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado(reloj=lambda: datetime(2026, 11, 28, 12, 0, tzinfo=UTC))
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


@pytest.fixture
def grafo():
    return construir_grafo(InMemorySaver(), usar_llm_del_entorno=False)


def llega_un_ingreso(belo, monto="1000.00") -> dict:
    belo.simular_deposito(monto)
    ingreso = registrar_ingreso(monto, "USD", "Estudio Norte (EE.UU.)")
    return {"tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente,
            "monto": str(ingreso.monto), "moneda": "USD"}


def por_tipo(agente: Agente) -> dict:
    return {op.tipo: op for op in listar_operaciones(limite=1000) if op.agente == agente}


def test_los_pagos_esperan_la_conversion_pero_no_las_alcancias(belo, grafo):
    hilo = iniciar_flujo(llega_un_ingreso(belo), grafo)

    ingresos = por_tipo(Agente.INGRESOS)
    assert ingresos[TipoOperacion.SEPARAR_IMPUESTOS].estado == E.ESPERANDO_PERSONA
    assert TipoOperacion.AHORRO_RENDIMIENTO not in ingresos   # el ahorro llega al final, con el reparto
    conversion = ingresos[TipoOperacion.CONVERSION]
    assert conversion.estado == E.ESPERANDO_CONFIRMACION
    assert por_tipo(Agente.PAGOS) == {}                       # sin pesos todavía: no se decide ningún pago
    [pausa] = estado_flujo(hilo, grafo)["esperando"]
    assert pausa["fase"] == "ingresos"
    assert [p["op_id"] for p in pausa["pendientes"]] == [conversion.id]   # las alcancías no frenan

    # La persona aprueba en Belo y el verificador (todavía no existe) lo confirma.
    belo.simular_aprobacion(conversion.resultado["id_belo"])
    transicionar(conversion.id, E.ESPERANDO_CONFIRMACION, E.EJECUTADA, mensaje="verificador (prueba)")
    reanudar_flujo(hilo, grafo)

    pagos = por_tipo(Agente.PAGOS)
    assert pagos, "con la conversión confirmada, el flujo sigue a pagos"
    alquiler = next(op for op in pagos.values() if op.destino == "comercio:alquiler")
    assert alquiler.estado == E.REQUIERE_APROBACION           # supera el límite; no bloqueado por saldo
    assert por_tipo(Agente.INGRESOS)[TipoOperacion.SEPARAR_IMPUESTOS].estado == E.ESPERANDO_PERSONA


def test_el_flujo_termina_si_solo_quedan_alcancias_por_mover(belo, grafo):
    # Sin gastos fijos: no hay conversión ni pagos. Sobran 1.000 − 200 de impuestos = 800, el
    # reparto propone guardarlos (respaldo, sin IA) y la persona aprueba. Impuestos y ahorro
    # esperan a que ella los mueva a sus alcancías, y eso no frena el flujo.
    guardar_reglas(Reglas(pagos=ReglasPagos(comercios_permitidos=[], gastos_fijos=[])))
    hilo = iniciar_flujo(llega_un_ingreso(belo), grafo)
    assert estado_flujo(hilo, grafo)["esperando"][0]["fase"] == "reparto"
    responder_reparto(hilo, {"accion": "aprobar"}, grafo)

    ops = listar_operaciones(limite=1000)
    assert {op.tipo for op in ops} == {TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO}
    assert {op.estado for op in ops} == {E.ESPERANDO_PERSONA}
    assert estado_flujo(hilo, grafo)["terminado"]
    assert {op.resultado["instruccion"]["alcancia_id"] for op in ops} == {"1", "2"}
    assert sum(Decimal(op.resultado["instruccion"]["monto"]) for op in ops) == Decimal("1000.00")
