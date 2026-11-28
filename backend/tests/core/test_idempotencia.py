import threading
from decimal import Decimal

import pytest

from backend.belo import ErrorBeloNoDisponible
from backend.core.idempotencia import GestorIdempotencia, calcular_hash_payload
from backend.core.maquina_estados import transicionar
from backend.core.modelos import ClaveReutilizada, EstadoEjecucion, EstadoOperacion
from backend.core.reconciliacion import reconciliar

gestor = GestorIdempotencia()


def test_1_misma_operacion_dos_veces_una_sola_reserva(crear_operacion):
    op = crear_operacion()
    r1 = gestor.reservar_operacion(op)
    r2 = gestor.reservar_operacion(op)
    assert r1 == r2
    assert gestor.marcar_procesando(op.clave_idempotencia) is True
    assert gestor.marcar_procesando(op.clave_idempotencia) is False  # el segundo no ejecuta


def test_2_hilos_simultaneos_solo_uno_procesa(crear_operacion):
    op = crear_operacion()
    barrera, ganadores = threading.Barrier(10), []

    def intentar():
        barrera.wait()
        gestor.reservar_operacion(op)
        if gestor.marcar_procesando(op.clave_idempotencia):
            ganadores.append(1)

    hilos = [threading.Thread(target=intentar) for _ in range(10)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(ganadores) == 1


def test_3_misma_clave_otro_monto_se_rechaza(crear_operacion):
    op = crear_operacion()
    gestor.reservar_operacion(op)
    distinta = op.model_copy(update={"monto": Decimal("300.00")})
    with pytest.raises(ClaveReutilizada):
        gestor.reservar(distinta.id, distinta.clave_idempotencia, calcular_hash_payload(distinta))


def test_hash_ignora_formato_del_monto(crear_operacion):
    op = crear_operacion()
    assert calcular_hash_payload(op) == calcular_hash_payload(op.model_copy(update={"monto": Decimal(200)}))


def test_completada_guarda_resultado(crear_operacion):
    op = crear_operacion()
    gestor.reservar_operacion(op)
    gestor.marcar_procesando(op.clave_idempotencia)
    gestor.marcar_completada(op.clave_idempotencia, "belo_1", {"ok": True})
    reserva = gestor.obtener_estado(op.clave_idempotencia)
    assert reserva.estado == EstadoEjecucion.COMPLETADA
    assert reserva.resultado == {"ok": True}
    # Una vez completada, nadie más puede marcarla procesando.
    assert gestor.marcar_procesando(op.clave_idempotencia) is False


def test_9_desconocida_no_vuelve_a_procesando(crear_operacion):
    op = crear_operacion()
    gestor.reservar_operacion(op)
    gestor.marcar_procesando(op.clave_idempotencia)
    gestor.marcar_desconocida(op.clave_idempotencia)
    assert gestor.marcar_procesando(op.clave_idempotencia) is False
    assert [r.clave_idempotencia for r in gestor.listar_desconocidas()] == [op.clave_idempotencia]


# ---------------------------------------------------------------- reconciliación


class BeloFalso:
    def __init__(self, respuesta=None, caido=False):
        self.respuesta, self.caido, self.consultas = respuesta, caido, 0

    def consultar_operacion(self, clave):
        self.consultas += 1
        if self.caido:
            raise ErrorBeloNoDisponible("sin respuesta")
        return self.respuesta


def _dejar_desconocida(op):
    transicionar(op.id, "propuesta", "aprobada")
    transicionar(op.id, "aprobada", "ejecutando")
    gestor.reservar_operacion(op)
    gestor.marcar_procesando(op.clave_idempotencia)
    gestor.marcar_desconocida(op.clave_idempotencia)
    transicionar(op.id, "ejecutando", "desconocida")


def test_4_reconciliar_cuando_belo_si_proceso(crear_operacion):
    op = crear_operacion()
    _dejar_desconocida(op)
    belo = BeloFalso({"encontrada": True, "estado": "completada",
                      "resultado": {"ok": True, "referencia_externa": "belo_9"}})
    final = reconciliar(op.id, belo)
    assert final.estado == EstadoOperacion.EJECUTADA
    assert gestor.obtener_estado(op.clave_idempotencia).estado == EstadoEjecucion.COMPLETADA


def test_reconciliar_cuando_belo_no_proceso(crear_operacion):
    op = crear_operacion()
    _dejar_desconocida(op)
    final = reconciliar(op.id, BeloFalso({"encontrada": False}))
    assert final.estado == EstadoOperacion.FALLIDA


def test_reconciliar_con_belo_caido_no_cambia_nada(crear_operacion):
    op = crear_operacion()
    _dejar_desconocida(op)
    final = reconciliar(op.id, BeloFalso(caido=True))
    assert final.estado == EstadoOperacion.DESCONOCIDA


def test_reconciliar_ignora_operaciones_que_no_son_desconocidas(crear_operacion):
    op = crear_operacion()
    belo = BeloFalso({"encontrada": False})
    assert reconciliar(op.id, belo).estado == EstadoOperacion.PROPUESTA
    assert belo.consultas == 0
