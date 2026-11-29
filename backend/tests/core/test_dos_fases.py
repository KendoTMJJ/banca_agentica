"""Ejecución en dos fases (cotizar → confirmar) y espera a la persona, sin simulador."""

from decimal import Decimal

import pytest

from backend.belo import ErrorBeloNoDisponible, ErrorBeloRechazo
from backend.core.ejecucion import ejecutar_en_dos_fases, esperar_a_la_persona
from backend.core.idempotencia import gestor_idempotencia
from backend.core.modelos import EstadoEjecucion, EstadoOperacion
from backend.core.operaciones import obtener_operacion

E = EstadoOperacion
COTIZACION = {"id": "tx-1", "monto": "100.00", "moneda": "USD", "estado": "cotizada"}
CONFIRMACION = {"id": "tx-1", "estado": "esperando_aprobacion", "link": "https://belo/aprobar/tx-1",
                "vence_aprobacion": "2026-11-28T13:00:00+00:00"}


@pytest.fixture
def aprobada(crear_operacion, decidir):
    op = crear_operacion(tipo="conversion", monto=Decimal("100.00"), moneda_destino="ARS",
                         destino="cuenta_ars", ingreso_id="ing-1")
    decidir(op.id, "auto")
    return op


class Belo:
    """Cuenta las llamadas y falla a pedido."""

    def __init__(self, al_cotizar=None, al_confirmar=None):
        self.al_cotizar, self.al_confirmar = al_cotizar, al_confirmar
        self.cotizadas = self.confirmadas = 0

    def cotizar(self, _op):
        self.cotizadas += 1
        if self.al_cotizar:
            raise self.al_cotizar
        return COTIZACION

    def confirmar(self, _op, cotizacion):
        self.confirmadas += 1
        assert gestor_idempotencia.obtener_estado("conversion_ing-1").referencia_externa == cotizacion["id"]
        if self.al_confirmar:
            raise self.al_confirmar
        return CONFIRMACION


def ejecutar(op, belo):
    return ejecutar_en_dos_fases(op.id, belo.cotizar, belo.confirmar)


def test_cotiza_guarda_el_id_confirma_y_espera_la_aprobacion(aprobada):
    belo = Belo()
    final = ejecutar(aprobada, belo)

    assert final.estado == E.ESPERANDO_CONFIRMACION
    assert (final.resultado["id_belo"], final.resultado["link"]) == ("tx-1", "https://belo/aprobar/tx-1")
    reserva = gestor_idempotencia.obtener_estado(aprobada.clave_idempotencia)
    assert (reserva.estado, reserva.referencia_externa) == (EstadoEjecucion.PROCESANDO, "tx-1")


def test_una_segunda_vez_no_vuelve_a_llamar_a_belo(aprobada):
    belo = Belo()
    ejecutar(aprobada, belo)
    ejecutar(aprobada, belo)
    assert (belo.cotizadas, belo.confirmadas) == (1, 1)


@pytest.mark.parametrize("error", [ErrorBeloNoDisponible("timeout"), RuntimeError("se rompió")])
def test_si_falla_la_cotizacion_sigue_aprobada_porque_no_se_movio_nada(aprobada, error):
    with pytest.raises(type(error)):
        ejecutar(aprobada, Belo(al_cotizar=error))
    assert obtener_operacion(aprobada.id).estado == E.APROBADA
    assert gestor_idempotencia.obtener_estado(aprobada.clave_idempotencia) is None


def test_si_belo_rechaza_la_cotizacion_queda_fallida_sin_confirmar(aprobada):
    belo = Belo(al_cotizar=ErrorBeloRechazo("saldo_insuficiente"))
    final = ejecutar(aprobada, belo)
    assert final.estado == E.FALLIDA and final.resultado["error"] == "saldo_insuficiente"
    assert belo.confirmadas == 0


def test_un_timeout_al_confirmar_queda_desconocida_con_el_id_de_belo(aprobada):
    final = ejecutar(aprobada, Belo(al_confirmar=ErrorBeloNoDisponible("timeout")))
    assert final.estado == E.DESCONOCIDA
    reserva = gestor_idempotencia.obtener_estado(aprobada.clave_idempotencia)
    assert (reserva.estado, reserva.referencia_externa) == (EstadoEjecucion.DESCONOCIDA, "tx-1")


def test_si_belo_rechaza_al_confirmar_queda_fallida(aprobada):
    final = ejecutar(aprobada, Belo(al_confirmar=ErrorBeloRechazo("cotizacion_vencida")))
    assert final.estado == E.FALLIDA and final.resultado["id_belo"] == "tx-1"


def test_no_toca_lo_que_no_esta_aprobado(crear_operacion):
    op = crear_operacion()
    belo = Belo()
    assert ejecutar(op, belo).estado == E.PROPUESTA
    assert belo.cotizadas == 0


def test_esperar_a_la_persona_deja_la_instruccion_una_sola_vez(crear_operacion, decidir):
    op = crear_operacion(destino="1", ingreso_id="ing-1")
    decidir(op.id, "auto")
    instruccion = {"alcancia_id": "1", "monto": "200.00", "texto": "Mové 200.00 USD a tu alcancía «Impuestos»."}

    primera = esperar_a_la_persona(op.id, instruccion)
    segunda = esperar_a_la_persona(op.id, {**instruccion, "monto": "999.00"})

    assert primera.estado == segunda.estado == E.ESPERANDO_PERSONA
    assert segunda.resultado["instruccion"]["monto"] == "200.00"   # no se reescribe
