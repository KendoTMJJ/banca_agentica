"""Configuración: todo sale de backend/.env, con validación y valores por defecto documentados."""

import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from backend import config

EJEMPLO = config.RAIZ_BACKEND / ".env.example"
CODIGO = Path(config.__file__).read_text(encoding="utf-8")


def variables_del_ejemplo() -> set[str]:
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", EJEMPLO.read_text(encoding="utf-8"), re.MULTILINE))


def variables_del_codigo() -> set[str]:
    nombres = set(re.findall(r'"([A-Z][A-Z0-9_]{2,})"', CODIGO))
    nombres |= {f"COTIZACION_RESPALDO_{m}" for m in config.RESPALDO_POR_DEFECTO}
    nombres |= {f"COTIZACION_RANGO_{m}" for m in config.RANGOS_POR_DEFECTO}
    return nombres - {"BANCA_CARGAR_ENV", "ARS", "BRL", "COP", "PEN", "MXN", "CLP", "BOB", "USD", "USDC"}


def test_cada_variable_del_codigo_esta_documentada_en_el_ejemplo():
    faltan = variables_del_codigo() - variables_del_ejemplo()
    assert not faltan, f"Documentar en .env.example: {sorted(faltan)}"


def test_el_ejemplo_no_documenta_variables_que_no_existen():
    sobran = variables_del_ejemplo() - variables_del_codigo() - {
        "MODELO_LLM", "MODELO_LLM_EXPLICADOR", "GOOGLE_API_KEY", "LLM_TIMEOUT"}   # se leen por agente (por_agente)
    assert not sobran, f"El .env.example documenta variables inexistentes: {sorted(sobran)}"


def test_el_ejemplo_no_trae_claves():
    for linea in EJEMPLO.read_text(encoding="utf-8").splitlines():
        if re.match(r"^\s*[A-Z_]*(KEY|SECRET|TOKEN)[A-Z_]*=", linea):
            pytest.fail(f"Clave sin comentar en .env.example: {linea}")


def test_los_valores_del_ejemplo_son_los_por_defecto(monkeypatch):
    for nombre in variables_del_ejemplo():
        monkeypatch.delenv(nombre, raising=False)
    sin_env = (config.api_puerto(), config.belo_mcp_url(), config.cotizacion_url(), config.cotizacion_cache_segundos(),
               config.belo_revisar_ingresos_segundos(), config.zona_horaria(), config.cotizaciones_respaldo(),
               config.rangos_razonables(), config.llm_timeout_por_defecto())
    texto = EJEMPLO.read_text(encoding="utf-8")
    for linea in texto.splitlines():
        if (m := re.match(r"^([A-Z][A-Z0-9_]+)=(.*)$", linea)):
            monkeypatch.setenv(m.group(1), m.group(2))
    con_env = (config.api_puerto(), config.belo_mcp_url(), config.cotizacion_url(), config.cotizacion_cache_segundos(),
               config.belo_revisar_ingresos_segundos(), config.zona_horaria(), config.cotizaciones_respaldo(),
               config.rangos_razonables(), config.llm_timeout_por_defecto())
    assert sin_env == con_env


@pytest.mark.parametrize(("valor", "horas"), [("-03:00", -3), ("-05:00", -5), ("+01:00", 1), ("-0300", -3),
                                              ("abc", -3), ("+15:00", -3)])
def test_zona_horaria(monkeypatch, valor, horas):
    monkeypatch.setenv("ZONA_HORARIA", valor)
    assert config.zona_horaria().utcoffset(None) == timedelta(hours=horas)


@pytest.mark.parametrize(("valor", "esperado"), [(None, 8000), ("9000", 9000), ("abc", 8000), ("0", 8000),
                                                 ("70000", 8000)])
def test_puerto_validado(monkeypatch, valor, esperado):
    if valor is None:
        monkeypatch.delenv("API_PUERTO", raising=False)
    else:
        monkeypatch.setenv("API_PUERTO", valor)
    assert config.api_puerto() == esperado


@pytest.mark.parametrize(("valor", "esperado"), [("true", True), ("sí", True), ("0", False), ("quizás", False)])
def test_booleanos(monkeypatch, valor, esperado):
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", valor)
    assert config.cotizacion_offline() is esperado


def test_tasas_y_rangos_de_respaldo(monkeypatch):
    monkeypatch.setenv("COTIZACION_RESPALDO_ARS", "1500")
    monkeypatch.setenv("COTIZACION_RESPALDO_BRL", "-5")                 # inválido → por defecto
    monkeypatch.setenv("COTIZACION_RANGO_COP", "2000-9000")
    monkeypatch.setenv("COTIZACION_RANGO_PEN", "10-1")                  # mínimo mayor que máximo → por defecto
    assert config.cotizaciones_respaldo()["ARS"] == Decimal(1500)
    assert config.cotizaciones_respaldo()["BRL"] == Decimal("5.50")
    assert config.rangos_razonables()["COP"] == (Decimal(2000), Decimal(9000))
    assert config.rangos_razonables()["PEN"] == (Decimal("1.5"), Decimal(10))


def test_el_nucleo_usa_las_tasas_de_respaldo_configuradas(monkeypatch):
    from backend.core.decision import cotizaciones_respaldo, rangos_razonables

    monkeypatch.setenv("COTIZACION_RESPALDO_ARS", "1500")
    monkeypatch.setenv("COTIZACION_RANGO_ARS", "1000-2000")
    assert cotizaciones_respaldo("ARS") == {"USD-ARS": Decimal(1500)}
    assert rangos_razonables()["USD-ARS"] == (Decimal(1000), Decimal(2000))


def test_rutas_relativas_a_backend_o_absolutas(monkeypatch, tmp_path):
    monkeypatch.setenv("RUTA_DATOS", "otra_carpeta")
    monkeypatch.delenv("RUTA_BD", raising=False)
    assert config.ruta_bd() == config.RAIZ_BACKEND / "otra_carpeta" / "banca.sqlite"
    monkeypatch.setenv("RUTA_BD", str(tmp_path / "x.sqlite"))
    assert config.ruta_bd() == tmp_path / "x.sqlite"


def test_la_zona_horaria_cambia_que_es_hoy(monkeypatch):
    from datetime import UTC, datetime

    from backend.core.reglas import _mismo_mes

    # 30/11 22:00 en Argentina ya es 1/12 en UTC: con -03:00 sigue siendo noviembre.
    fecha = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
    referencia = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
    monkeypatch.setenv("ZONA_HORARIA", "-03:00")
    assert _mismo_mes(fecha, referencia) is True
    monkeypatch.setenv("ZONA_HORARIA", "+00:00")
    assert _mismo_mes(fecha, referencia) is False


def test_api_host_por_defecto_solo_local(monkeypatch):
    monkeypatch.delenv("API_HOST", raising=False)
    assert config.api_host() == "127.0.0.1"


def test_la_url_de_precios_debe_ser_https(monkeypatch):
    from backend.belo.cotizaciones import consultar_api_precios

    monkeypatch.setenv("BELO_PRECIOS_URL", "file:///etc/passwd")
    with pytest.raises(ValueError, match="https"):
        consultar_api_precios()
