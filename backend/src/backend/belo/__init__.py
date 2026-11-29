import threading

from backend import config, contexto
from backend.belo.cliente import ClienteBelo, ErrorBeloNoDisponible, ErrorBeloRechazo

__all__ = ["ClienteBelo", "ErrorBeloNoDisponible", "ErrorBeloRechazo", "cerrar_clientes", "obtener_belo",
           "olvidar_cliente"]

_candado = threading.Lock()
_instancia: ClienteBelo | None = None                 # sin usuario (demo, pruebas, consola)
_por_usuario: dict[str, ClienteBelo] = {}             # uno por persona


def _crear() -> ClienteBelo:
    """Se llama con el contexto del usuario ya fijado: el simulador toma su carpeta y el cliente MCP
    abre la sesión con el token delegado de ESA persona."""
    usuario = contexto.usuario()
    if config.belo_modo() == "simulado":
        from backend.belo.simulado import ClienteBeloSimulado

        return ClienteBeloSimulado()
    from backend.belo.mcp import ClienteBeloMCP

    if usuario is None:
        return ClienteBeloMCP()
    from backend.belo.mcp_conexion import sesion_belo_delegada

    # Sin archivo de tokens: la credencial es la delegación de la persona (módulo de sesiones).
    return ClienteBeloMCP(abrir_sesion=lambda: sesion_belo_delegada(usuario), exigir_login=False)


def obtener_belo() -> ClienteBelo:
    """El cliente de Belo del usuario actual: UNA instancia por persona y proceso.

    Con candado (doble verificación): si varios hilos lo piden a la vez en el primer uso,
    todos reciben la misma instancia. Dos simuladores tendrían cada uno su copia del saldo
    y de las claves de idempotencia, y se pisarían al guardar.

    Por defecto es Belo real, por su MCP (BELO_MODO=mcp). El simulador (BELO_MODO=simulado) queda
    para las pruebas automáticas y la demo.
    """
    global _instancia
    usuario = contexto.usuario()
    if usuario is None:
        if _instancia is None:
            with _candado:
                if _instancia is None:
                    _instancia = _crear()
        return _instancia
    cliente = _por_usuario.get(usuario)
    if cliente is None:
        with _candado:
            cliente = _por_usuario.get(usuario)
            if cliente is None:
                cliente = _por_usuario[usuario] = _crear()
    return cliente


def olvidar_cliente(usuario: str) -> None:
    """Al cerrar todas las sesiones de una persona: su sesión MCP se cierra y se suelta el cliente."""
    with _candado:
        cliente = _por_usuario.pop(usuario, None)
    if cliente is not None and hasattr(cliente, "cerrar"):
        cliente.cerrar()


def cerrar_clientes() -> None:
    """Al apagar la API: cierra en orden la sesión MCP de cada cliente abierto."""
    with _candado:
        clientes = [*_por_usuario.values(), *([_instancia] if _instancia is not None else [])]
    for cliente in clientes:
        if hasattr(cliente, "cerrar"):
            cliente.cerrar()
