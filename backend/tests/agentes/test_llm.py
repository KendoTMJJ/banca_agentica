"""Configuración única del LLM: qué modelo usa cada agente y que el tiempo máximo corte de verdad."""

import threading
import time

import pytest
from pydantic import BaseModel

from backend.agentes import llm as modulo


class Respuesta(BaseModel):
    texto: str


class LLMFalso:
    def __init__(self, respuesta, demora=0.0):
        self.respuesta, self.demora = respuesta, demora
        self.termino = threading.Event()

    def with_structured_output(self, _esquema):
        return self

    def invoke(self, _mensajes):
        time.sleep(self.demora)
        self.termino.set()
        return self.respuesta


@pytest.fixture(autouse=True)
def entorno_limpio(monkeypatch):
    """Que nada exportado en la máquina (MODELO_LLM_*, LLM_TIMEOUT_*) cambie el resultado."""
    import os

    for variable in list(os.environ):
        if variable.startswith(("MODELO_LLM", "LLM_TIMEOUT", "LLM_USAR", "LLM_MODELO_", "OLLAMA_")):
            monkeypatch.delenv(variable)


def test_sin_modelo_no_hay_llm():
    assert modulo.obtener_llm("planificador") is None


def test_todos_usan_el_modelo_general_salvo_que_tengan_uno_propio(monkeypatch):
    monkeypatch.setenv("MODELO_LLM", "google_genai:general")
    monkeypatch.setenv("MODELO_LLM_EXPLICADOR", "groq:rapido")
    assert modulo.modelo_configurado("planificador") == "google_genai:general"
    assert modulo.modelo_configurado("explicador") == "groq:rapido"
    assert modulo.modelo_configurado() == "google_genai:general"


def test_el_modelo_se_crea_una_sola_vez(monkeypatch):
    creados = []
    monkeypatch.setattr(modulo, "_crear_modelo",
                        modulo.lru_cache(maxsize=8)(lambda m, _s: creados.append(m) or object()))
    monkeypatch.setenv("MODELO_LLM", "google_genai:general")
    assert modulo.obtener_llm("planificador") is modulo.obtener_llm("traductor")
    assert creados == ["google_genai:general"]


@pytest.mark.parametrize(("valor", "esperado"), [(None, 20.0), ("5", 5.0), ("abc", 20.0), ("0", 20.0), ("-3", 20.0),
                                                 ("inf", 20.0), ("nan", 20.0)])
def test_tiempo_maximo(monkeypatch, valor, esperado):
    if valor is not None:
        monkeypatch.setenv("LLM_TIMEOUT", valor)
    assert modulo.segundos_maximos() == esperado


def test_tiempo_maximo_propio_del_agente(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT", "20")
    monkeypatch.setenv("LLM_TIMEOUT_EXPLICADOR", "8")
    assert modulo.segundos_maximos("explicador") == 8.0
    assert modulo.segundos_maximos("planificador") == 20.0


def test_respuesta_estructurada_y_dict():
    assert modulo.invocar_estructurado(LLMFalso(Respuesta(texto="hola")), Respuesta, [], 1).texto == "hola"
    assert modulo.invocar_estructurado(LLMFalso({"texto": "hola"}), Respuesta, [], 1).texto == "hola"


def test_respuesta_con_otra_forma_falla():
    with pytest.raises(TypeError):
        modulo.invocar_estructurado(LLMFalso("texto suelto"), Respuesta, [], 1)


def test_el_tiempo_maximo_corta_sin_esperar_al_llm():
    lento = LLMFalso(Respuesta(texto="tarde"), demora=1.0)
    inicio = time.monotonic()
    with pytest.raises(TimeoutError):
        modulo.invocar_estructurado(lento, Respuesta, [], 0.05)
    assert time.monotonic() - inicio < 0.5          # antes esperaba el segundo completo
    assert not lento.termino.is_set()


@pytest.mark.parametrize("modelo", ["proveedor_inexistente:x", "groq:sin-paquete-instalado"])
def test_si_el_modelo_no_se_puede_crear_devuelve_none_y_reintenta_despues(monkeypatch, modelo):
    modulo._crear_modelo.cache_clear()
    monkeypatch.setenv("MODELO_LLM", modelo)
    assert modulo.obtener_llm("planificador") is None
    assert modulo._crear_modelo.cache_info().currsize == 0      # la falla no queda guardada


def test_el_cliente_recibe_tiempo_maximo_y_un_solo_intento(monkeypatch):
    import langchain.chat_models as cm

    recibido = {}
    monkeypatch.setattr(cm, "init_chat_model", lambda modelo, **kw: recibido.update(kw, modelo=modelo) or object())
    modulo._crear_modelo.cache_clear()
    monkeypatch.setenv("MODELO_LLM", "google_genai:prueba")
    monkeypatch.setenv("LLM_TIMEOUT", "7")
    assert modulo.obtener_llm("planificador") is not None
    assert recibido == {"modelo": "google_genai:prueba", "timeout": 7.0, "max_retries": 1}
    modulo._crear_modelo.cache_clear()


def test_ollama_recibe_url_tiempo_maximo_y_valida_el_modelo(monkeypatch):
    import langchain.chat_models as cm

    recibido = {}
    monkeypatch.setattr(cm, "init_chat_model", lambda modelo, **kw: recibido.update(kw, modelo=modelo) or object())
    modulo._crear_modelo.cache_clear()
    monkeypatch.setenv("MODELO_LLM", "ollama:qwen3:8b")
    monkeypatch.setenv("OLLAMA_TIMEOUT", "90")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:11434/")
    monkeypatch.delenv("OLLAMA_CONTEXTO", raising=False)
    assert modulo.obtener_llm("planificador") is not None
    assert recibido == {"modelo": "ollama:qwen3:8b", "base_url": "http://127.0.0.1:11434",
                        "client_kwargs": {"timeout": 90.0}, "validate_model_on_init": True}
    modulo._crear_modelo.cache_clear()


def test_ollama_con_contexto_propio(monkeypatch):
    import langchain.chat_models as cm

    recibido = {}
    monkeypatch.setattr(cm, "init_chat_model", lambda modelo, **kw: recibido.update(kw) or object())
    modulo._crear_modelo.cache_clear()
    monkeypatch.setenv("MODELO_LLM", "ollama:llama3.2")
    monkeypatch.setenv("OLLAMA_CONTEXTO", "8192")
    modulo.obtener_llm("planificador")
    assert recibido["num_ctx"] == 8192 and "max_retries" not in recibido
    assert "reasoning" not in recibido          # sin OLLAMA_RAZONAR no se envía
    modulo._crear_modelo.cache_clear()
    monkeypatch.setenv("OLLAMA_RAZONAR", "false")
    modulo.obtener_llm("planificador")
    assert recibido["reasoning"] is False
    modulo._crear_modelo.cache_clear()


def test_local_y_nube_se_mezclan_por_agente(monkeypatch):
    monkeypatch.setenv("MODELO_LLM", "ollama:qwen3:8b")
    monkeypatch.setenv("MODELO_LLM_EXPLICADOR", "google_genai:gemini")
    assert modulo.es_local(modulo.modelo_configurado("planificador"))
    assert not modulo.es_local(modulo.modelo_configurado("explicador"))


@pytest.mark.parametrize(("usar", "esperado"), [("local", "ollama:qwen2.5:7b"), ("NUBE", "google_genai:gemini"),
                                                ("otra-cosa", "groq:de-siempre"), (None, "groq:de-siempre")])
def test_interruptor_local_o_nube(monkeypatch, usar, esperado):
    monkeypatch.setenv("LLM_MODELO_LOCAL", "ollama:qwen2.5:7b")
    monkeypatch.setenv("LLM_MODELO_NUBE", "google_genai:gemini")
    monkeypatch.setenv("MODELO_LLM", "groq:de-siempre")
    if usar:
        monkeypatch.setenv("LLM_USAR", usar)
    assert modulo.modelo_configurado("planificador") == esperado


def test_el_modelo_propio_del_agente_gana_sobre_el_interruptor(monkeypatch):
    monkeypatch.setenv("LLM_USAR", "local")
    monkeypatch.setenv("LLM_MODELO_LOCAL", "ollama:qwen2.5:7b")
    monkeypatch.setenv("MODELO_LLM_EXPLICADOR", "google_genai:gemini")
    assert modulo.modelo_configurado("explicador") == "google_genai:gemini"
    assert modulo.modelo_configurado("planificador") == "ollama:qwen2.5:7b"


def test_un_modelo_local_espera_mas_que_la_nube(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT", "20")
    monkeypatch.setenv("LLM_USAR", "local")
    monkeypatch.setenv("LLM_MODELO_LOCAL", "ollama:qwen2.5:7b")
    monkeypatch.setenv("LLM_MODELO_NUBE", "google_genai:gemini")
    assert modulo.segundos_maximos("planificador") == 120.0         # OLLAMA_TIMEOUT por defecto
    monkeypatch.setenv("LLM_TIMEOUT_PLANIFICADOR", "45")
    assert modulo.segundos_maximos("planificador") == 45.0          # el del agente sigue mandando
    monkeypatch.setenv("LLM_USAR", "nube")
    monkeypatch.delenv("LLM_TIMEOUT_PLANIFICADOR")
    assert modulo.segundos_maximos("planificador") == 20.0


def test_ollama_sin_servidor_usa_el_respaldo_y_avisa(monkeypatch, capsys):
    monkeypatch.setenv("MODELO_LLM", "ollama:modelo-que-no-existe")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")       # nadie escucha ahí
    modulo._crear_modelo.cache_clear()
    assert modulo.probar() == 1
    salida = capsys.readouterr().out
    assert "ollama serve" in salida and "ollama pull modelo-que-no-existe" in salida
    assert modulo._crear_modelo.cache_info().currsize == 0


class Item(BaseModel):
    nombre: str
    valor: str | None = None


class ConOpcionales(BaseModel):
    items: list[Item] = []
    razon: str
    alerta: str | None = None


def test_esquema_estricto_vuelve_obligatorio_todo_incluso_lo_anidado():
    esquema = modulo.esquema_estricto(ConOpcionales)
    assert set(esquema["required"]) == {"items", "razon", "alerta"}
    assert set(esquema["$defs"]["Item"]["required"]) == {"nombre", "valor"}
    # obligatorio no es "no nulo": alerta sigue aceptando null
    assert {"type": "null"} in esquema["properties"]["alerta"]["anyOf"]


class OllamaFalso(LLMFalso):
    _llm_type = "chat-ollama"

    def with_structured_output(self, esquema):
        self.pedido = esquema
        return self


def test_con_ollama_se_pide_el_esquema_estricto_y_se_valida_con_pydantic():
    llm = OllamaFalso({"items": [{"nombre": "ahorro", "valor": "303.70"}], "razon": "ok", "alerta": None})
    respuesta = modulo.invocar_estructurado(llm, ConOpcionales, [], 1)
    assert isinstance(respuesta, ConOpcionales) and respuesta.items[0].valor == "303.70"
    assert isinstance(llm.pedido, dict) and "items" in llm.pedido["required"]


def test_con_otros_proveedores_se_pide_el_modelo_tal_cual():
    llm = OllamaFalso(Respuesta(texto="hola"))
    llm._llm_type = "google_genai"
    modulo.invocar_estructurado(llm, Respuesta, [], 1)
    assert llm.pedido is Respuesta


def test_nombre_de_agente_con_espacios_o_guiones(monkeypatch):
    monkeypatch.setenv("MODELO_LLM", "general")
    monkeypatch.setenv("MODELO_LLM_MI_AGENTE", "propio")
    assert modulo.modelo_configurado("mi agente") == modulo.modelo_configurado("mi-agente") == "propio"


def test_prueba_rapida_sin_modelo_avisa(capsys):
    assert modulo.probar() == 1 and "MODELO_LLM" in capsys.readouterr().out


def test_prueba_rapida_con_modelo_que_responde(monkeypatch, capsys):
    monkeypatch.setenv("MODELO_LLM", "google_genai:prueba")
    monkeypatch.setattr(modulo, "obtener_llm", lambda agente=None: LLMFalso(modulo._Eco(respuesta="listo")))
    assert modulo.probar() == 0
    salida = capsys.readouterr().out
    assert "OK: respondió 'listo'" in salida and "google_genai:prueba" in salida


def test_prueba_rapida_si_no_se_puede_crear(monkeypatch, capsys):
    monkeypatch.setenv("MODELO_LLM", "proveedor_inexistente:x")
    modulo._crear_modelo.cache_clear()
    assert modulo.probar() == 1 and "No se pudo crear" in capsys.readouterr().out
