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


class FlujoNoEncontrado(LookupError):
    """Mismo nombre que la del grafo: la API reconoce ambas con es_flujo_no_encontrado()."""


def es_flujo_no_encontrado(error: Exception) -> bool:
    # Por nombre: la del grafo vive en agentes/grafo.py, que la API no importa directamente.
    return type(error).__name__ == "FlujoNoEncontrado"


def es_sin_propuesta_pendiente(error: Exception) -> bool:
    return type(error).__name__ == "SinPropuestaPendiente"


class Flujo(Protocol):
    def iniciar(self, evento: dict) -> str: ...
    def reanudar(self, thread_id: str) -> None: ...
    def estado(self, thread_id: str) -> dict: ...
    def responder_reparto(self, thread_id: str, pedido: dict) -> None: ...
    def reiniciar(self) -> int: ...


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

    def estado(self, thread_id: str) -> dict:
        raise FlujoNoEncontrado(f"No hay un flujo con thread_id {thread_id} (grafo no conectado)")

    def responder_reparto(self, thread_id: str, pedido: dict) -> None:
        raise FlujoNoEncontrado(f"No hay un flujo con thread_id {thread_id} (grafo no conectado)")

    def reiniciar(self) -> int:
        return 0


class FlujoGrafo:
    """Adaptador al grafo real (backend.agentes.grafo)."""

    provisional = False

    def __init__(self, grafo) -> None:
        self._grafo = grafo   # el módulo

    def iniciar(self, evento: dict) -> str:
        return self._grafo.iniciar_flujo(evento)

    def reanudar(self, thread_id: str) -> None:
        self._grafo.reanudar_flujo(thread_id)

    def estado(self, thread_id: str) -> dict:
        return self._grafo.estado_flujo(thread_id)

    def responder_reparto(self, thread_id: str, pedido: dict) -> None:
        self._grafo.responder_reparto(thread_id, pedido)

    def reiniciar(self) -> int:
        """Borra todos los checkpoints (con la API pública del checkpointer). Devuelve cuántos flujos."""
        checkpointer = self._grafo.obtener_grafo().checkpointer
        hilos = {c.config["configurable"]["thread_id"] for c in checkpointer.list(None)}
        for hilo in hilos:
            checkpointer.delete_thread(hilo)
        return len(hilos)


def obtener_flujo() -> Flujo:
    try:
        from backend.agentes import grafo
    except ImportError:
        return FlujoProvisional()
    return FlujoGrafo(grafo)


def obtener_cliente_belo() -> ClienteBelo:
    """El cliente de Belo del usuario de la petición (lo fija ``sesiones.api.autorizar``)."""
    return obtener_belo()


def usuarios_para_vigias() -> list[str | None]:
    """A quién atienden los vigías en este ciclo. Si la base de control falla, a nadie (y avisa)."""
    from backend.sesiones.servicio import usuarios_para_vigias as consultar

    try:
        return consultar()
    except Exception:
        log.exception("No se pudo leer a quién atender en este ciclo")
        return []


# Alias para los endpoints (forma recomendada por FastAPI; las pruebas reemplazan las funciones de arriba).
BeloDep = Annotated[ClienteBelo, Depends(obtener_cliente_belo)]
FlujoDep = Annotated[Flujo, Depends(obtener_flujo)]
