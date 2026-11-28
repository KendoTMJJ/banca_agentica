"""Dos flujos a la vez no pueden aprobar 'auto' el mismo gasto fijo (pago doble)."""

import threading
import time
from decimal import Decimal

from backend.core.decision import decidir_operacion
from backend.core.modelos import EstadoOperacion


class BeloLento:
    """Tarda en dar los saldos: abre la ventana en la que antes se colaba el duplicado."""

    def __init__(self, barrera):
        self.barrera = barrera

    def obtener_saldos(self):
        try:
            self.barrera.wait(timeout=0.5)
        except threading.BrokenBarrierError:
            pass
        time.sleep(0.05)
        return [{"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "5000.00"},
                {"cuenta": "cuenta_ars", "moneda": "ARS", "disponible": "900000.00"}]

    def obtener_cotizacion(self, de, a):
        return {"tasa": "1150.00", "fuente": "api"}


def test_dos_decisiones_simultaneas_del_mismo_gasto_fijo_aprueban_solo_una(crear_operacion):
    datos = {"agente": "pagos", "tipo": "pago", "monto": Decimal("9.99"), "moneda": "USD",
             "origen": "cuenta_usd", "destino": "comercio:streaming_plus", "motivo": "gasto fijo"}
    a = crear_operacion(thread_id="hilo-a", **datos)
    b = crear_operacion(thread_id="hilo-b", **datos)
    belo = BeloLento(threading.Barrier(2))
    resultados = {}
    hilos = [threading.Thread(target=lambda o=o: resultados.update({o.id: decidir_operacion(o.id, belo)}))
             for o in (a, b)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    estados = sorted(r.estado.value for r in resultados.values())
    assert estados.count(EstadoOperacion.APROBADA.value) == 1, estados
