"""Auditoría: nadie aprueba sin el motor o sin la persona."""

import threading
from decimal import Decimal

import pytest

from backend.core._llaves import LLAVE_MOTOR, LLAVE_PERSONA
from backend.core.bitacora import listar_eventos
from backend.core.decision import (
    aprobar_operacion,
    decidir_operacion,
    rechazar_operacion,
)
from backend.core.ejecucion import ejecutar_operacion
from backend.core.ingresos import registrar_ingreso
from backend.core.maquina_estados import aplicar_decision, transicionar
from backend.core.modelos import Decision, EstadoOperacion, TransicionInvalida
from backend.core.operaciones import obtener_operacion

CASINO = {"agente": "pagos", "tipo": "pago", "monto": Decimal(9000), "destino": "comercio:casino"}
INTERNET = {"agente": "pagos", "tipo": "pago", "monto": Decimal(500), "destino": "comercio:internet"}


class Belo:
    def __init__(self):
        self.pagos = 0

    def obtener_saldos(self):
        return [{"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "99999"}]

    def pagar(self, op):
        self.pagos += 1
        return {"ok": True, "referencia_externa": "r"}


def test_1_una_decision_fabricada_no_se_puede_aplicar(crear_operacion):
    op = crear_operacion(**CASINO)
    belo = Belo()
    with pytest.raises(TransicionInvalida):
        aplicar_decision(op.id, Decision(decision="auto", regla_aplicada="inventada", detalle=""))
    assert ejecutar_operacion(op.id, belo.pagar).estado == EstadoOperacion.PROPUESTA
    assert belo.pagos == 0


def test_1_ni_siquiera_con_transicionar_y_campos_de_decision(crear_operacion):
    op = crear_operacion(**CASINO)
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "propuesta", "aprobada", decision="auto", regla_aplicada="inventada")


def test_1_la_llave_de_la_persona_no_sirve_para_decidir(crear_operacion):
    op = crear_operacion(**CASINO)
    with pytest.raises(TransicionInvalida):
        aplicar_decision(op.id, Decision(decision="auto", regla_aplicada="x", detalle=""), llave=LLAVE_PERSONA)


def test_2_un_agente_no_puede_aprobar_en_nombre_de_la_persona(crear_operacion):
    op = crear_operacion(**INTERNET)
    assert decidir_operacion(op.id, belo=Belo()).estado == EstadoOperacion.REQUIERE_APROBACION
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "requiere_aprobacion", "aprobada")
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "requiere_aprobacion", "aprobada", llave=LLAVE_MOTOR)
    assert obtener_operacion(op.id).estado == EstadoOperacion.REQUIERE_APROBACION


def test_3_el_motor_aplica_con_su_llave_y_la_persona_con_la_suya(crear_operacion):
    op = crear_operacion(**INTERNET)
    decidir_operacion(op.id, belo=Belo())
    final = aprobar_operacion(op.id, aprobado_por="valentina", comentario="desde el celular")
    assert final.estado == EstadoOperacion.APROBADA
    mensajes = [e.mensaje for e in listar_eventos(operacion_id=op.id)]
    assert any("aprobada por valentina: desde el celular" in m for m in mensajes)


def test_rechazo_registra_quien_rechazo(crear_operacion):
    op = crear_operacion(**INTERNET)
    decidir_operacion(op.id, belo=Belo())
    rechazar_operacion(op.id, aprobado_por="valentina")
    assert any("rechazada por valentina" in e.mensaje for e in listar_eventos(operacion_id=op.id))


def test_5_decidir_dos_veces_devuelve_la_misma_decision(crear_operacion):
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    op = crear_operacion(ingreso_id=ingreso.id)
    primera = decidir_operacion(op.id, belo=Belo())
    segunda = decidir_operacion(op.id, belo=Belo())
    assert primera.estado == segunda.estado == EstadoOperacion.APROBADA
    transiciones = [e for e in listar_eventos(operacion_id=op.id) if e.tipo == "transicion"]
    assert len(transiciones) == 1


def test_5_corridas_simultaneas_deciden_una_vez_sin_errores(crear_operacion):
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    op = crear_operacion(ingreso_id=ingreso.id)
    barrera, estados, errores = threading.Barrier(8), [], []

    def decidir():
        barrera.wait()
        try:
            estados.append(decidir_operacion(op.id, belo=Belo()).estado)
        except Exception as e:  # noqa: BLE001 - la prueba quiere ver cualquier error
            errores.append(e)

    hilos = [threading.Thread(target=decidir) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []
    assert set(estados) == {EstadoOperacion.APROBADA}
    assert len([e for e in listar_eventos(operacion_id=op.id) if e.tipo == "transicion"]) == 1
