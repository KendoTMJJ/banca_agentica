"""Configuración única del LLM para todos los agentes (planificador, explicador, traductor…).

Un solo lugar decide qué modelo se usa y cuánto se le espera. Los agentes piden el modelo con
``obtener_llm("explicador")`` y lo consultan con ``invocar_estructurado(...)``; nadie llama a
``init_chat_model`` por su cuenta.

Variables de entorno (en ``backend/.env``, nunca en el repo):

- ``MODELO_LLM``: modelo de todos los agentes, con el formato de ``init_chat_model``,
  p. ej. ``google_genai:gemini-3.5-flash-lite``. Sin él, cada agente usa su respaldo determinista.
- ``MODELO_LLM_<AGENTE>``: opcional, cambia el modelo de un agente (p. ej. ``MODELO_LLM_EXPLICADOR``).
- ``LLM_TIMEOUT`` / ``LLM_TIMEOUT_<AGENTE>``: segundos máximos de espera (20 por defecto).

La API key la lee el proveedor de LangChain desde el entorno (p. ej. ``GOOGLE_API_KEY``).
El LLM nunca recibe herramientas de escritura: solo devuelve texto estructurado que Python valida.
"""

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from backend import config

log = logging.getLogger("backend.agentes.llm")


def _variable(nombre: str, agente: str | None) -> str | None:
    """La variable propia del agente (<NOMBRE>_<AGENTE>) gana sobre la general."""
    return config.por_agente(nombre, agente)


def modelo_configurado(agente: str | None = None) -> str | None:
    return _variable("MODELO_LLM", agente)


def segundos_maximos(agente: str | None = None) -> float:
    texto = _variable("LLM_TIMEOUT", agente)
    try:
        segundos = float(texto) if texto else config.llm_timeout_por_defecto()
    except ValueError:
        return config.llm_timeout_por_defecto()
    return segundos if math.isfinite(segundos) and segundos > 0 else config.llm_timeout_por_defecto()


@lru_cache(maxsize=8)
def _crear_modelo(modelo: str, segundos: float):
    # Import tardío: las pruebas y los respaldos no lo necesitan.
    from langchain.chat_models import init_chat_model

    # El cliente también tiene límite: sin esto Gemini espera sin tope y reintenta 6 veces, y el
    # hilo seguiría gastando cuota después del corte. Sin temperature: Gemini 3+ no la acepta.
    return init_chat_model(modelo, timeout=segundos, max_retries=config.llm_reintentos())


def obtener_llm(agente: str | None = None):
    """Modelo del agente (se crea una sola vez y se reutiliza).

    None si no hay modelo configurado **o si no se pudo crear** (falta la API key, falta el paquete
    del proveedor…): el agente usa su respaldo en vez de romper el flujo. Una falla no queda en
    caché, así que se reintenta en la siguiente llamada.
    """
    modelo = modelo_configurado(agente)
    if not modelo:
        return None
    try:
        return _crear_modelo(modelo, segundos_maximos(agente))
    except Exception as error:  # noqa: BLE001 - sin modelo usable, el agente usa su respaldo
        # Solo el tipo: el mensaje del proveedor podría incluir datos de configuración.
        log.warning("No se pudo crear el modelo %s (%s); se usa el respaldo", modelo, type(error).__name__)
        return None


def invocar_con_tiempo_maximo(funcion, *args: Any, segundos: float) -> Any:
    """Corre ``funcion(*args)`` y lanza ``TimeoutError`` si tarda más de ``segundos``.

    Sin ``with``: el ``with`` de un ejecutor espera a que el hilo termine al salir, así que el
    tiempo máximo no cortaba nada. Con ``shutdown(wait=False)`` el flujo sigue enseguida; el hilo
    colgado termina solo en segundo plano y su resultado se descarta.
    """
    ejecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="llm")
    try:
        return ejecutor.submit(funcion, *args).result(timeout=segundos)
    finally:
        ejecutor.shutdown(wait=False, cancel_futures=True)


def invocar_estructurado[Esquema: BaseModel](llm, esquema: type[Esquema], mensajes: list, segundos: float) -> Esquema:
    """Pide una respuesta con la forma de ``esquema``. Lanza excepción si falla, tarda o no encaja.

    Quien llama decide qué hacer ante el error (normalmente, su respaldo determinista).
    """
    respuesta = invocar_con_tiempo_maximo(llm.with_structured_output(esquema).invoke, mensajes, segundos=segundos)
    if isinstance(respuesta, dict):
        respuesta = esquema.model_validate(respuesta)
    if not isinstance(respuesta, esquema):
        raise TypeError(f"el LLM no devolvió un {esquema.__name__}")
    return respuesta


# ---------------------------------------------------------------- prueba rápida del modelo configurado


class _Eco(BaseModel):
    respuesta: str


def probar(agente: str = "planificador") -> int:
    """Comprueba que el modelo de backend/.env responde con salida estructurada. Nunca imprime la clave.

        uv run python -m backend.agentes.llm            (o: ... llm explicador)
    """
    import time

    modelo = modelo_configurado(agente)
    if not modelo:
        print("No hay modelo configurado: completa MODELO_LLM (y la clave del proveedor) en backend/.env.")
        return 1
    print(f"Modelo para '{agente}': {modelo} · tiempo máximo: {segundos_maximos(agente)} s")
    llm = obtener_llm(agente)
    if llm is None:
        print("No se pudo crear el modelo: revisa el nombre, la clave (p. ej. GOOGLE_API_KEY) y que el paquete "
              "del proveedor esté instalado. Mientras tanto, los agentes usan su respaldo.")
        return 1
    from langchain_core.messages import HumanMessage

    inicio = time.monotonic()
    try:
        eco = invocar_estructurado(llm, _Eco, [HumanMessage('Responde solo con la palabra "listo" en el campo respuesta.')],
                                   segundos_maximos(agente))
    except Exception as error:  # noqa: BLE001 - es una prueba: se informa el tipo de error, nunca su texto
        codigo = getattr(error, "code", None) or getattr(getattr(error, "__cause__", None), "code", None)
        pistas = {429: "superaste el límite gratuito: espera o usa otra clave",
                  401: "la clave no es válida", 403: "la clave no tiene permiso para este modelo",
                  404: "ese modelo no existe con ese nombre: revisa el id en AI Studio",
                  503: "el modelo está saturado del lado del proveedor: reintenta más tarde o elige otro",
                  504: "el proveedor no alcanzó a responder (saturado): reintenta más tarde o elige otro"}
        pista = pistas.get(codigo, "si fue por tiempo, sube LLM_TIMEOUT o elige un modelo más liviano")
        print(f"El modelo no respondió ({type(error).__name__}{f' {codigo}' if codigo else ''}) en "
              f"{time.monotonic() - inicio:.1f} s: {pista}. Mientras tanto, los agentes usan su respaldo.")
        return 1
    print(f"OK: respondió {eco.respuesta!r} en {time.monotonic() - inicio:.1f} s. Los agentes ya usan este modelo.")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(probar(sys.argv[1] if len(sys.argv) > 1 else "planificador"))
