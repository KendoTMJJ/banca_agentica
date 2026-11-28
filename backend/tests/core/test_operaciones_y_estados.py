import threading

import pytest

from backend.core._llaves import LLAVE_MOTOR, LLAVE_PERSONA
from backend.core.bitacora import listar_eventos
from backend.core.maquina_estados import aplicar_decision, transicionar
from backend.core.modelos import (
    Decision,
    EstadoOperacion,
    Operacion,
    OperacionInvalida,
    OperacionNoEncontrada,
    TipoDecision,
    TransicionInvalida,
)
from backend.core.operaciones import (
    guardar_explicacion,
    guardar_operacion,
    listar_operaciones,
    obtener_operacion,
)


def test_guardar_y_leer_conserva_id_y_clave(crear_operacion):
    op = crear_operacion()
    leida = obtener_operacion(op.id)
    assert leida.clave_idempotencia == op.clave_idempotencia
    assert str(leida.monto) == "200.00"
    assert leida.estado == EstadoOperacion.PROPUESTA


def test_operacion_inexistente():
    with pytest.raises(OperacionNoEncontrada):
        obtener_operacion("no-existe")


def test_listar_filtra_por_estado(crear_operacion, decidir):
    a = crear_operacion()
    crear_operacion()
    decidir(a.id, "auto")
    assert [o.id for o in listar_operaciones(estado="aprobada")] == [a.id]


def test_aplicar_decision_guarda_regla_y_fecha(crear_operacion):
    op = crear_operacion()
    decision = Decision(decision=TipoDecision.REQUIERE_APROBACION, regla_aplicada="pagos.limite", detalle="x")
    actualizada = aplicar_decision(op.id, decision, llave=LLAVE_MOTOR)
    assert actualizada.estado == EstadoOperacion.REQUIERE_APROBACION
    assert actualizada.regla_aplicada == "pagos.limite"
    assert actualizada.decidido_en is not None


# ---------------------------------------------------------------- auditoría: saltarse el motor


@pytest.mark.parametrize("cambio", [
    {"estado": "aprobada"},
    {"decision": "auto"},
    {"regla_aplicada": "inventada"},
])
def test_no_se_puede_guardar_una_operacion_ya_decidida(cambio):
    """Hallazgo 1: solo entran propuestas sin decidir."""
    datos = {"thread_id": "t", "agente": "pagos", "tipo": "pago", "monto": "9000", "moneda": "USD",
             "origen": "cuenta_usd", "destino": "comercio:casino", "motivo": "x", **cambio}
    with pytest.raises(OperacionInvalida):
        guardar_operacion(Operacion(**datos))
    assert listar_operaciones() == []


def test_no_se_sale_de_propuesta_sin_decision_del_motor(crear_operacion):
    """Hallazgo 2."""
    op = crear_operacion()
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "propuesta", "aprobada")
    assert obtener_operacion(op.id).estado == EstadoOperacion.PROPUESTA


def test_la_decision_debe_coincidir_con_el_estado(crear_operacion):
    op = crear_operacion()
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "propuesta", "aprobada", decision="bloqueada", regla_aplicada="x")


def test_transicion_fallida_no_deja_rastro_en_bitacora(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "bloqueada")
    antes = len(listar_eventos(operacion_id=op.id))
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "requiere_aprobacion", "aprobada", llave=LLAVE_PERSONA)
    assert len(listar_eventos(operacion_id=op.id)) == antes


# ---------------------------------------------------------------- máquina de estados


def test_transicion_no_permitida_por_el_contrato(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "bloqueada")
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "bloqueada", "aprobada")


def test_desconocida_no_vuelve_a_ejecutando(crear_operacion, poner_ejecutando):
    """Prueba 9 (parte de estados): una 'desconocida' no se reintenta a ciegas."""
    op = crear_operacion()
    poner_ejecutando(op.id)
    transicionar(op.id, "ejecutando", "desconocida")
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "desconocida", "ejecutando")


def test_aprobar_dos_veces_la_segunda_falla(crear_operacion, decidir):
    """Prueba 7: la segunda aprobación recibe TransicionInvalida (HTTP 409)."""
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    transicionar(op.id, "requiere_aprobacion", "aprobada", llave=LLAVE_PERSONA)
    with pytest.raises(TransicionInvalida):
        transicionar(op.id, "requiere_aprobacion", "aprobada", llave=LLAVE_PERSONA)


def test_aprobaciones_simultaneas_solo_una_gana(crear_operacion, decidir):
    op = crear_operacion()
    decidir(op.id, "requiere_aprobacion")
    barrera, exitos, errores = threading.Barrier(8), [], []

    def aprobar():
        barrera.wait()
        try:
            transicionar(op.id, "requiere_aprobacion", "aprobada", llave=LLAVE_PERSONA)
            exitos.append(1)
        except TransicionInvalida:
            errores.append(1)

    hilos = [threading.Thread(target=aprobar) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(exitos) == 1
    assert len(errores) == 7


def test_ejecutada_registra_fecha_y_bitacora(crear_operacion, poner_ejecutando):
    op = crear_operacion()
    poner_ejecutando(op.id)
    final = transicionar(op.id, "ejecutando", "ejecutada", resultado={"referencia_externa": "belo_1"})
    assert final.ejecutado_en is not None
    assert final.resultado == {"referencia_externa": "belo_1"}
    tipos = [e.tipo for e in listar_eventos(operacion_id=op.id)]
    assert tipos.count("transicion") == 3
    assert "propuesta_creada" in tipos


def test_explicacion_no_cambia_estado(crear_operacion):
    op = crear_operacion()
    actualizada = guardar_explicacion(op.id, "Aparté 200 USD para impuestos")
    assert actualizada.explicacion == "Aparté 200 USD para impuestos"
    assert actualizada.estado == EstadoOperacion.PROPUESTA


def test_estado_sobrevive_reinicio(crear_operacion, decidir):
    """Prueba 5: los datos viven en SQLite, no en memoria."""
    op = crear_operacion()
    decidir(op.id, "auto")
    # Una conexión nueva (como tras reiniciar el backend) ve el mismo estado.
    assert obtener_operacion(op.id).estado == EstadoOperacion.APROBADA
