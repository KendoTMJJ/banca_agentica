"""Verificador y reconciliación por id de Belo, con el simulador y con el grafo real."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import backend.belo as paquete_belo
from backend.agentes.ejecutor import ejecutar_aprobadas
from backend.agentes.grafo import (
    construir_grafo,
    estado_flujo,
    iniciar_flujo,
    reanudar_flujo,
)
from backend.api.verificacion import verificar_y_reanudar
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core.ingresos import registrar_ingreso
from backend.core.modelos import Agente, EstadoOperacion, TipoOperacion
from backend.core.operaciones import listar_operaciones, obtener_operacion
from backend.core.reconciliacion import reconciliar
from backend.core.verificacion import verificar_pendientes, verificar_una

E = EstadoOperacion
AHORA = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class Reloj:
    def __init__(self):
        self.ahora = AHORA

    def __call__(self):
        return self.ahora


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def belo(tmp_path, monkeypatch, reloj):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setenv("PERMITIR_COTIZACION_RESPALDO", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado(reloj=reloj)
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


@pytest.fixture
def aprobada(crear_operacion, decidir):
    def _crear(**datos):
        op = crear_operacion(**datos)
        decidir(op.id, "auto")
        return op

    return _crear


def conversion_en_belo(aprobada, belo):
    op = aprobada(tipo="conversion", monto=Decimal("100.00"), moneda="USD", moneda_destino="ARS",
                  origen="cuenta_usd", destino="cuenta_ars", ingreso_id="ing-1", motivo="convierto")
    ejecutar_aprobadas([op.id], belo)
    return obtener_operacion(op.id)


def impuestos_en_espera(aprobada, belo, monto="20.00", ingreso="ing-1"):
    op = aprobada(tipo="separar_impuestos", monto=Decimal(monto), moneda="USD", origen="cuenta_usd",
                  destino="1", ingreso_id=ingreso, motivo="20%")
    ejecutar_aprobadas([op.id], belo)
    return obtener_operacion(op.id)


# ---------------------------------------------------------------- confirmaciones en Belo


def test_confirmada_en_belo_queda_ejecutada_con_lo_recibido(belo, aprobada):
    op = conversion_en_belo(aprobada, belo)
    assert op.estado == E.ESPERANDO_CONFIRMACION
    assert verificar_pendientes(belo).cerradas == []          # todavía no la confirmó

    belo.simular_aprobacion(op.resultado["id_belo"])
    [cerrada] = verificar_pendientes(belo).cerradas

    assert cerrada.estado == E.EJECUTADA
    assert Decimal(cerrada.resultado["monto_recibido"]) > 0
    assert cerrada.resultado["transaccion"]["estado"] == "completada"


def test_rechazada_en_belo_queda_fallida(belo, aprobada):
    op = conversion_en_belo(aprobada, belo)
    belo.simular_aprobacion(op.resultado["id_belo"], aprobar=False)
    assert verificar_una(op.id, belo).estado == E.FALLIDA


def test_vencida_sin_confirmar_queda_fallida(belo, aprobada, reloj):
    op = conversion_en_belo(aprobada, belo)
    reloj.ahora = datetime(2026, 11, 28, 13, 0, tzinfo=UTC)   # pasaron los 15 minutos
    final = verificar_una(op.id, belo)
    assert final.estado == E.FALLIDA and final.resultado["error"] == "vencida"


def test_verificar_dos_veces_no_cambia_nada(belo, aprobada):
    op = conversion_en_belo(aprobada, belo)
    belo.simular_aprobacion(op.resultado["id_belo"])
    assert len(verificar_pendientes(belo).cerradas) == 1
    assert verificar_pendientes(belo).cerradas == []


# ---------------------------------------------------------------- alcancías


def test_el_dinero_en_la_alcancia_cierra_la_operacion(belo, aprobada):
    op = impuestos_en_espera(aprobada, belo)
    assert op.estado == E.ESPERANDO_PERSONA
    belo.simular_deposito_en_alcancia("1", "10.00")
    assert verificar_pendientes(belo).cerradas == []          # movió menos de lo pedido

    belo.simular_deposito_en_alcancia("1", "10.00")
    [cerrada] = verificar_pendientes(belo).cerradas
    assert cerrada.id == op.id and cerrada.estado == E.EJECUTADA


def test_el_mismo_dinero_no_cierra_dos_operaciones(belo, aprobada):
    primera = impuestos_en_espera(aprobada, belo, "20.00", "ing-1")
    segunda = impuestos_en_espera(aprobada, belo, "30.00", "ing-2")
    belo.simular_deposito_en_alcancia("1", "20.00")

    assert [op.id for op in verificar_pendientes(belo).cerradas] == [primera.id]
    assert obtener_operacion(segunda.id).estado == E.ESPERANDO_PERSONA


# ---------------------------------------------------------------- reconciliación por id de Belo


def test_timeout_al_confirmar_se_reconcilia_por_el_id_de_belo(belo, aprobada):
    op = aprobada(tipo="conversion", monto=Decimal("100.00"), moneda="USD", moneda_destino="ARS",
                  origen="cuenta_usd", destino="cuenta_ars", ingreso_id="ing-1", motivo="convierto")
    belo.configurar_fallas("timeout_despues")
    ejecutar_aprobadas([op.id], belo)
    assert obtener_operacion(op.id).estado == E.DESCONOCIDA

    # Belo sí recibió la confirmación: vuelve a esperar a la persona (antes quedaba fallida).
    vuelta = reconciliar(op.id, belo)
    assert vuelta.estado == E.ESPERANDO_CONFIRMACION
    [tx] = belo._estado["transacciones"].values()
    assert vuelta.resultado["id_belo"] == tx["id"]

    belo.simular_aprobacion(tx["id"])
    assert verificar_una(op.id, belo).estado == E.EJECUTADA
    assert len(belo._estado["transacciones"]) == 1            # nunca se mandó dos veces


# ---------------------------------------------------------------- con el grafo: el flujo sigue solo


class FlujoDePrueba:
    def __init__(self, grafo):
        self.grafo = grafo

    def reanudar(self, thread_id):
        reanudar_flujo(thread_id, self.grafo)


def test_al_confirmar_la_conversion_el_flujo_sigue_a_pagos(belo, monkeypatch):
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")          # con el gimnasio pagado a mano este mes
    grafo = construir_grafo(InMemorySaver(), usar_llm_del_entorno=False)
    belo.simular_deposito("1000.00")
    ingreso = registrar_ingreso(Decimal("1000.00"), "USD", "Estudio Norte")
    hilo = iniciar_flujo({"tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente,
                          "monto": "1000.00", "moneda": "USD"}, grafo)
    conversion = next(op for op in listar_operaciones(limite=100) if op.tipo == TipoOperacion.CONVERSION)
    assert not [op for op in listar_operaciones(limite=100) if op.agente == Agente.PAGOS]

    belo.simular_aprobacion(conversion.resultado["id_belo"])
    resultado = verificar_y_reanudar(belo, FlujoDePrueba(grafo))

    assert resultado.flujos_reanudados == [hilo]
    pagos = [op for op in listar_operaciones(limite=100) if op.agente == Agente.PAGOS]
    assert pagos, "ya hay pagos"
    assert "comercio:gimnasio" not in {op.destino for op in pagos}   # ya lo pagó por su cuenta
    assert estado_flujo(hilo, grafo)["esperando"]


# ---------------------------------------------------------------- lo que dice el explicador


def test_el_explicador_cuenta_las_esperas_y_por_que_fallo(belo, aprobada):
    from backend.agentes import explicador as ex
    from backend.core.modelos import Reglas

    esperando = conversion_en_belo(aprobada, belo)
    alcancia = impuestos_en_espera(aprobada, belo)

    def frase(op):
        return ex.frase_plantilla(op, None, ex.visual_decision(op, Reglas(), Decimal(1150), []))

    assert "confirmes en su app" in frase(esperando)
    assert "mueve el dinero a tu alcancía" in frase(alcancia)
    resumen = ex.resumen_plantilla(ex._conteo([esperando, alcancia]))
    assert "confirmes en Belo" in resumen and "muevas a tu alcancía" in resumen

    belo.simular_aprobacion(esperando.resultado["id_belo"], aprobar=False)
    assert "lo rechazaste en Belo" in frase(verificar_una(esperando.id, belo))
