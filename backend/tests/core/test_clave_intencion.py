"""Clave por intención: la base de datos frena la creación repetida de la misma propuesta."""

import threading
from decimal import Decimal

import pytest

from backend.core.ingresos import registrar_ingreso
from backend.core.modelos import (
    ClaveReutilizada,
    Operacion,
    OperacionInvalida,
    clave_de_intencion,
)
from backend.core.operaciones import guardar_operacion, listar_operaciones


def impuestos(ingreso_id: str | None, **cambios) -> Operacion:
    datos = {
        "thread_id": "hilo-1", "agente": "ingresos", "tipo": "separar_impuestos", "monto": Decimal(200),
        "moneda": "USD", "origen": "cuenta_usd", "destino": "reserva_impuestos", "motivo": "20%",
        "ingreso_id": ingreso_id, **cambios,
    }
    return Operacion(**datos)


def test_clave_por_ingreso_para_impuestos_ahorro_y_conversion():
    for tipo in ("separar_impuestos", "ahorro_rendimiento", "conversion"):
        assert clave_de_intencion(tipo, "op1", "ing9") == f"{tipo}_ing9"


def test_pagos_y_tarjetas_conservan_clave_por_propuesta():
    assert clave_de_intencion("pago", "op1", "ing9") == "pago_op1"
    assert clave_de_intencion("congelar_tarjeta", "op1") == "congelar_tarjeta_op1"


def test_sin_ingreso_la_clave_es_por_propuesta():
    op = impuestos(None)
    assert op.clave_idempotencia == f"separar_impuestos_{op.id}"


def test_dos_corridas_crean_la_misma_propuesta_una_sola_fila():
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    a = guardar_operacion(impuestos(ingreso.id))
    b = guardar_operacion(impuestos(ingreso.id, thread_id="otro-hilo"))  # otro id aleatorio, misma intención
    assert a.id == b.id
    assert len(listar_operaciones()) == 1


def test_10_hilos_simultaneos_crean_una_sola_propuesta():
    """El caso del diagrama: todos miran a la vez; la base de datos deja pasar solo a uno."""
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    barrera, ids, errores = threading.Barrier(10), [], []

    def crear():
        barrera.wait()
        try:
            ids.append(guardar_operacion(impuestos(ingreso.id)).id)
        except Exception as e:  # noqa: BLE001 - la prueba quiere ver cualquier error
            errores.append(e)

    hilos = [threading.Thread(target=crear) for _ in range(10)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []
    assert len(set(ids)) == 1
    assert len(listar_operaciones()) == 1


def test_misma_clave_con_otro_monto_se_rechaza():
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    guardar_operacion(impuestos(ingreso.id))
    with pytest.raises(ClaveReutilizada):
        guardar_operacion(impuestos(ingreso.id, monto=Decimal(300)))


def test_un_agente_no_puede_inventar_la_clave():
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    with pytest.raises(OperacionInvalida):
        guardar_operacion(impuestos(ingreso.id, clave_idempotencia="mi_clave_propia"))


def test_pagos_iguales_siguen_siendo_propuestas_distintas():
    """Los pagos no usan clave por intención: un pago bloqueado puede volver a proponerse."""
    datos = {"thread_id": "t", "agente": "pagos", "tipo": "pago", "monto": Decimal("9.99"), "moneda": "USD",
             "origen": "cuenta_usd", "destino": "comercio:streaming_plus", "motivo": "x"}
    a, b = guardar_operacion(Operacion(**datos)), guardar_operacion(Operacion(**datos))
    assert a.id != b.id


def test_guardar_dos_veces_el_mismo_objeto_devuelve_el_mismo():
    op = impuestos(None)
    assert guardar_operacion(op).id == guardar_operacion(op).id
