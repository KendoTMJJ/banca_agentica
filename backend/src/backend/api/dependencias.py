"""Dependencias de la API: el cliente de Belo y el flujo de agentes.

Se resuelven aquí (no importando directo en cada endpoint) para que las pruebas puedan
reemplazarlas con `app.dependency_overrides` sin internet, sin LLM y sin tocar backend/datos.
"""

import logging
from typing import Annotated, Protocol
from uuid import uuid4

from fastapi import Depends

from backend.belo import ClienteBelo, obtener_belo

log = logging.getLogger("backend.api")


class Flujo(Protocol):
    def iniciar(self, evento: dict) -> str: ...
    def reanudar(self, thread_id: str) -> None: ...


class FlujoProvisional:
    """Mientras el grafo (persona 1) no exista: no corre agentes, solo devuelve un thread_id.

    El ingreso queda registrado igual, así que el frontend y las pruebas pueden avanzar.
    """

    provisional = True

    def iniciar(self, evento: dict) -> str:
        log.warning("Grafo de agentes no disponible: el ingreso se registró pero no se generó un plan")
        return str(uuid4())

    def reanudar(self, thread_id: str) -> None:
        return None


class FlujoGrafo:
    """Adaptador al grafo real: backend.agentes.grafo.iniciar_flujo / reanudar_flujo."""

    provisional = False

    def __init__(self, iniciar_flujo, reanudar_flujo) -> None:
        self._iniciar, self._reanudar = iniciar_flujo, reanudar_flujo

    def iniciar(self, evento: dict) -> str:
        return self._iniciar(evento)

    def reanudar(self, thread_id: str) -> None:
        self._reanudar(thread_id)


def obtener_flujo() -> Flujo:
    try:
        from backend.agentes.grafo import iniciar_flujo, reanudar_flujo
    except ImportError:
        return FlujoProvisional()
    return FlujoGrafo(iniciar_flujo, reanudar_flujo)


def obtener_cliente_belo() -> ClienteBelo:
    return obtener_belo()


# Alias para los endpoints (forma recomendada por FastAPI; las pruebas reemplazan las funciones de arriba).
BeloDep = Annotated[ClienteBelo, Depends(obtener_cliente_belo)]
FlujoDep = Annotated[Flujo, Depends(obtener_flujo)]
