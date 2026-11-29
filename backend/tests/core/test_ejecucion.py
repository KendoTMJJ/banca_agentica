import threading
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from backend.belo import ErrorBeloNoDisponible
from backend.core.ejecucion import ejecutar_operacion
from backend.core.idempotencia import gestor_idempotencia
from backend.core.modelos import EstadoEjecucion, EstadoOperacion, Reglas
from backend.core.operaciones import obtener_operacion
from backend.core.reconciliacion import recuperar_al_arrancar, recuperar_interrumpidas
from backend.core.reglas import calcular_gastado_en_mes


class BeloEscritura:
    """Belo falso que cuenta cuántas veces se llamó de verdad."""

    def __init__(self, respuesta=None, error=None):
        self.respuesta = respuesta or {"ok": True, "referencia_externa": "belo_1"}
        self.error, self.llamadas = error, 0
        self._candado = threading.Lock()

    def __call__(self, op):
        with self._candado:
            self.llamadas += 1
        if self.error:
            raise self.error
        return self.respuesta

    def consultar_operacion(self, clave):
        return {"encontrada": True, "estado": "completada", "resultado": self.respuesta}


def test_ejecucion_exitosa_y_repetida_llama_a_belo_una_vez(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "auto")
    belo = BeloEscritura()
    assert ejecutar_operacion(op.id, belo).estado == EstadoOperacion.EJECUTADA
    assert ejecutar_operacion(op.id, belo).estado == EstadoOperacion.EJECUTADA
    assert belo.llamadas == 1


@pytest.mark.parametrize("decision", ["bloqueada", "requiere_aprobacion"])
def test_8_lo_no_aprobado_nunca_llega_a_belo(crear_operacion, decidir, decision):
    op = crear_operacion()
    decidir(op.id, decision)
    belo = BeloEscritura()
    assert ejecutar_operacion(op.id, belo).estado.value == decision
    assert belo.llamadas == 0


def test_error_de_negocio_queda_fallida(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "auto")
    final = ejecutar_operacion(op.id, BeloEscritura({"ok": False, "error": "saldo_insuficiente"}))
    assert final.estado == EstadoOperacion.FALLIDA


def test_timeout_queda_desconocida_y_no_se_reintenta(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "auto")
    caido = BeloEscritura(error=ErrorBeloNoDisponible("timeout"))
    assert ejecutar_operacion(op.id, caido).estado == EstadoOperacion.DESCONOCIDA
    otro_intento = BeloEscritura()
    assert ejecutar_operacion(op.id, otro_intento).estado == EstadoOperacion.DESCONOCIDA
    assert otro_intento.llamadas == 0


def test_10_ejecutores_simultaneos_una_sola_llamada(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "auto")
    belo, barrera = BeloEscritura(), threading.Barrier(10)

    def ejecutar():
        barrera.wait()
        ejecutar_operacion(op.id, belo)

    hilos = [threading.Thread(target=ejecutar) for _ in range(10)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert belo.llamadas == 1
    assert obtener_operacion(op.id).estado == EstadoOperacion.EJECUTADA


# ---------------------------------------------------------------- auditoría: recuperación tras cortes


def test_corte_antes_de_llamar_a_belo_queda_fallida(crear_operacion, poner_ejecutando):
    """Hallazgo 5: reserva 'pendiente' = Belo nunca se llamó."""
    op = crear_operacion()
    poner_ejecutando(op.id)
    gestor_idempotencia.reservar_operacion(op)
    [recuperada] = recuperar_interrumpidas()
    assert recuperada.estado == EstadoOperacion.FALLIDA


def test_corte_durante_la_llamada_se_reconcilia(crear_operacion, poner_ejecutando):
    op = crear_operacion()
    poner_ejecutando(op.id)
    gestor_idempotencia.reservar_operacion(op)
    gestor_idempotencia.marcar_procesando(op.clave_idempotencia)  # y aquí se cortó
    [final] = recuperar_al_arrancar(BeloEscritura())
    assert final.estado == EstadoOperacion.EJECUTADA
    assert gestor_idempotencia.obtener_estado(op.clave_idempotencia).estado == EstadoEjecucion.COMPLETADA


def test_corte_despues_de_completar_se_cierra(crear_operacion, poner_ejecutando):
    op = crear_operacion()
    poner_ejecutando(op.id)
    gestor_idempotencia.reservar_operacion(op)
    gestor_idempotencia.marcar_procesando(op.clave_idempotencia)
    gestor_idempotencia.marcar_completada(op.clave_idempotencia, "belo_1", {"ok": True})
    [recuperada] = recuperar_interrumpidas()
    assert recuperada.estado == EstadoOperacion.EJECUTADA


# ---------------------------------------------------------------- gasto del mes


def test_gastado_en_mes_suma_pagos_ejecutados(crear_operacion, decidir):
    cotizaciones = {"USD-ARS": Decimal(1150)}
    for monto, moneda, origen in [("23000", "ARS", "cuenta_ars"), ("10", "USD", "cuenta_usd")]:
        op = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(monto), moneda=moneda,
                             origen=origen, destino="comercio:internet")
        decidir(op.id, "auto")
        ejecutar_operacion(op.id, BeloEscritura())
    no_pago = crear_operacion()  # impuestos: no cuenta
    decidir(no_pago.id, "auto")
    ejecutar_operacion(no_pago.id, BeloEscritura())

    assert calcular_gastado_en_mes(Reglas(), cotizaciones) == Decimal(30)
    mes_pasado = datetime(2020, 1, 15, tzinfo=UTC)
    assert calcular_gastado_en_mes(Reglas(), cotizaciones, referencia=mes_pasado) == 0
