"""Avisos de los agentes en la bitácora, para que la persona los vea.

Los nodos devuelven sus avisos en ``errores`` (el estado del grafo), pero eso solo lo ve el
código. Aquí quedan como eventos ``aviso`` de una operación: "no propuse tal pago porque…".
Si un nodo se reejecuta, el mismo aviso no se repite.
"""

from backend.core.bitacora import listar_eventos, registrar_evento

TIPO_EVENTO_AVISO = "aviso"


def registrar_avisos(operacion_id: str, mensajes: list[str]) -> None:
    """Registra cada mensaje una sola vez en la bitácora de ``operacion_id``."""
    if not mensajes:
        return
    ya_registrados = {
        e.mensaje for e in listar_eventos(limite=1000, operacion_id=operacion_id) if e.tipo == TIPO_EVENTO_AVISO
    }
    for mensaje in dict.fromkeys(mensajes):  # sin repetidos, en orden
        if mensaje not in ya_registrados:
            registrar_evento(operacion_id, TIPO_EVENTO_AVISO, mensaje)
