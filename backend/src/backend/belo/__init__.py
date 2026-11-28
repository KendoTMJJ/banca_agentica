from functools import cache

from backend.belo.cliente import ClienteBelo, ErrorBeloNoDisponible

__all__ = ["ClienteBelo", "ErrorBeloNoDisponible", "obtener_belo"]


@cache
def obtener_belo() -> ClienteBelo:
    from backend.belo.simulado import ClienteBeloSimulado
    return ClienteBeloSimulado()
