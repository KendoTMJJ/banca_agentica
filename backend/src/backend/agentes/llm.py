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
import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

SEGUNDOS_POR_DEFECTO = 20.0

log = logging.getLogger("backend.agentes.llm")


def _variable(nombre: str, agente: str | None) -> str | None:
    """La variable propia del agente gana sobre la general."""
    if agente:
        sufijo = re.sub(r"\W+", "_", agente).strip("_").upper()   # "mi agente" → MI_AGENTE
        propia = os.getenv(f"{nombre}_{sufijo}")
        if propia:
            return propia
    return os.getenv(nombre) or None


def modelo_configurado(agente: str | None = None) -> str | None:
    return _variable("MODELO_LLM", agente)


def segundos_maximos(agente: str | None = None) -> float:
    texto = _variable("LLM_TIMEOUT", agente)
    try:
        segundos = float(texto) if texto else SEGUNDOS_POR_DEFECTO
    except ValueError:
        return SEGUNDOS_POR_DEFECTO
    return segundos if math.isfinite(segundos) and segundos > 0 else SEGUNDOS_POR_DEFECTO


@lru_cache(maxsize=8)
def _crear_modelo(modelo: str, segundos: float):
    # Import tardío: las pruebas y los respaldos no lo necesitan.
    from langchain.chat_models import init_chat_model

    # El cliente también tiene límite: sin esto Gemini espera sin tope y reintenta 6 veces, y el
    # hilo seguiría gastando cuota después del corte. Sin temperature: Gemini 3+ no la acepta.
    return init_chat_model(modelo, timeout=segundos, max_retries=1)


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
