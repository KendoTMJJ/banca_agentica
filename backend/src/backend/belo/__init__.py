import threading

from backend.belo.cliente import ClienteBelo, ErrorBeloNoDisponible

__all__ = ["ClienteBelo", "ErrorBeloNoDisponible", "obtener_belo"]

_candado = threading.Lock()
_instancia: ClienteBelo | None = None


def obtener_belo() -> ClienteBelo:
    """El cliente de Belo, UNA sola instancia para todo el proceso.

    Con candado (doble verificación): si varios hilos lo piden a la vez en el primer uso,
    todos reciben la misma instancia. Dos simuladores tendrían cada uno su copia del saldo
    y de las claves de idempotencia, y se pisarían al guardar.
    """
    global _instancia
    if _instancia is None:
        with _candado:
            if _instancia is None:
                from backend.belo.simulado import ClienteBeloSimulado

                _instancia = ClienteBeloSimulado()
    return _instancia
