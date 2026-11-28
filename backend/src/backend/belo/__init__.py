import threading

from backend import config
from backend.belo.cliente import ClienteBelo, ErrorBeloNoDisponible, ErrorBeloRechazo

__all__ = ["ClienteBelo", "ErrorBeloNoDisponible", "ErrorBeloRechazo", "obtener_belo"]

_candado = threading.Lock()
_instancia: ClienteBelo | None = None


def obtener_belo() -> ClienteBelo:
    """El cliente de Belo, UNA sola instancia para todo el proceso.

    Con candado (doble verificación): si varios hilos lo piden a la vez en el primer uso,
    todos reciben la misma instancia. Dos simuladores tendrían cada uno su copia del saldo
    y de las claves de idempotencia, y se pisarían al guardar.

    Por defecto es Belo real, por su MCP (BELO_MODO=mcp). El simulador (BELO_MODO=simulado) queda
    solo para las pruebas automáticas.
    """
    global _instancia
    if _instancia is None:
        with _candado:
            if _instancia is None:
                if config.belo_modo() == "simulado":
                    from backend.belo.simulado import ClienteBeloSimulado

                    _instancia = ClienteBeloSimulado()
                else:
                    from backend.belo.mcp import ClienteBeloMCP

                    _instancia = ClienteBeloMCP()
    return _instancia
