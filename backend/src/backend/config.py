"""Configuración del backend: TODO lo configurable sale de aquí, leído de ``backend/.env``.

- Al importarse carga ``backend/.env`` (sin pisar lo que ya esté exportado). Las pruebas lo apagan
  con BANCA_CARGAR_ENV=false para no usar claves reales.
- Cada función lee la variable en el momento: un cambio en el entorno se ve al instante.
- Un valor inválido no rompe nada: se usa el valor por defecto y queda un aviso en el log.
- Los valores por defecto de abajo son los mismos que documenta ``backend/.env.example``.

Lo que NO es configuración y por eso no está aquí:
- El mandato de la persona (porcentajes, límites, gastos fijos): vive en la base y se cambia con
  ``PUT /reglas``.
- Los códigos de Belo (USDT, ARGt…) y sus pares: son parte del contrato con la API de Belo.
"""

import logging
import math
import os
import re
from datetime import timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import load_dotenv

from backend import contexto

log = logging.getLogger("backend.config")

RAIZ_BACKEND = Path(__file__).resolve().parents[2]          # .../backend
ARCHIVO_ENV = RAIZ_BACKEND / ".env"

if os.getenv("BANCA_CARGAR_ENV", "true").strip().lower() != "false":
    load_dotenv(ARCHIVO_ENV)

MONEDAS_LOCALES = ("ARS", "BRL", "COP", "PEN", "MXN", "CLP", "BOB")


# ---------------------------------------------------------------- lectura con validación


def _crudo(nombre: str) -> str | None:
    valor = os.getenv(nombre)
    return valor.strip() if valor and valor.strip() else None


def _invalido(nombre: str, defecto) -> None:
    log.warning("%s tiene un valor inválido: se usa %r", nombre, defecto)


def texto(nombre: str, defecto: str) -> str:
    return _crudo(nombre) or defecto


def numero(nombre: str, defecto: float, minimo: float | None = None) -> float:
    crudo = _crudo(nombre)
    if crudo is None:
        return defecto
    try:
        valor = float(crudo)
    except ValueError:
        _invalido(nombre, defecto)
        return defecto
    if not math.isfinite(valor) or (minimo is not None and valor < minimo):
        _invalido(nombre, defecto)
        return defecto
    return valor


def entero(nombre: str, defecto: int, minimo: int | None = None, maximo: int | None = None) -> int:
    crudo = _crudo(nombre)
    if crudo is None:
        return defecto
    try:
        valor = int(crudo)
    except ValueError:
        _invalido(nombre, defecto)
        return defecto
    if (minimo is not None and valor < minimo) or (maximo is not None and valor > maximo):
        _invalido(nombre, defecto)
        return defecto
    return valor


def booleano(nombre: str, defecto: bool) -> bool:
    crudo = _crudo(nombre)
    if crudo is None:
        return defecto
    if crudo.lower() in {"1", "true", "si", "sí", "yes"}:
        return True
    if crudo.lower() in {"0", "false", "no"}:
        return False
    _invalido(nombre, defecto)
    return defecto


def lista(nombre: str, defecto: tuple[str, ...]) -> list[str]:
    crudo = _crudo(nombre)
    return [p.strip() for p in crudo.split(",") if p.strip()] if crudo else list(defecto)


def ruta(nombre: str, defecto: Path) -> Path:
    """Relativa a backend/ si no es absoluta."""
    crudo = _crudo(nombre)
    camino = Path(crudo) if crudo else defecto
    return camino if camino.is_absolute() else RAIZ_BACKEND / camino


def _decimal_positivo(nombre: str, defecto: Decimal) -> Decimal:
    crudo = _crudo(nombre)
    if crudo is None:
        return defecto
    try:
        valor = Decimal(crudo)
    except InvalidOperation:
        _invalido(nombre, defecto)
        return defecto
    if not valor.is_finite() or valor <= 0:
        _invalido(nombre, defecto)
        return defecto
    return valor


# ---------------------------------------------------------------- general


def zona_horaria() -> timezone:
    """ZONA_HORARIA como desplazamiento de UTC, p. ej. "-03:00" (Argentina) o "-05:00" (Colombia).
    Define qué es "hoy" y "este mes" para el tope diario y el presupuesto."""
    crudo = texto("ZONA_HORARIA", "-03:00")
    coincide = re.fullmatch(r"([+-])(\d{1,2}):?(\d{2})?", crudo)
    if not coincide or int(coincide.group(2)) > 14:
        _invalido("ZONA_HORARIA", "-03:00")
        return timezone(timedelta(hours=-3))
    signo = -1 if coincide.group(1) == "-" else 1
    return timezone(signo * timedelta(hours=int(coincide.group(2)), minutes=int(coincide.group(3) or 0)))


def ruta_datos_global() -> Path:
    """Carpeta de datos locales (ignorada por git). Lo compartido vive aquí: la base de control de
    usuarios y sesiones, y las llaves del módulo de sesiones."""
    return ruta("RUTA_DATOS", Path("datos"))


def ruta_datos() -> Path:
    """Los datos del usuario actual: ``datos/usuarios/<id>/``. Sin usuario (demo, pruebas), ``datos/``."""
    usuario = contexto.usuario()
    return ruta_datos_global() / "usuarios" / usuario if usuario else ruta_datos_global()


def _ruta_del_usuario(nombre: str, archivo: str) -> Path:
    """Con un usuario, siempre dentro de su carpeta. ``RUTA_BD`` y compañía solo aplican sin usuario:
    una ruta fija compartida mezclaría el dinero de dos personas."""
    if contexto.usuario():
        return ruta_datos() / archivo
    return ruta(nombre, ruta_datos() / archivo)


def ruta_bd() -> Path:
    return _ruta_del_usuario("RUTA_BD", "banca.sqlite")


def ruta_checkpoints() -> Path:
    return _ruta_del_usuario("RUTA_CHECKPOINTS", "checkpoints.sqlite")


def ruta_control() -> Path:
    """Base de control del módulo de sesiones (usuarios, sesiones, delegaciones). Una para todos."""
    return ruta("RUTA_CONTROL", ruta_datos_global() / "control.sqlite")


# ---------------------------------------------------------------- API


def api_host() -> str:
    """127.0.0.1 por defecto. Con AUTH_MODO=demo la API no tiene autenticación: no exponerla a la red."""
    return texto("API_HOST", "127.0.0.1")


def api_puerto() -> int:
    return entero("API_PUERTO", 8000, minimo=1, maximo=65535)


def api_recargar() -> bool:
    return booleano("API_RECARGAR", True)


def origenes_cors() -> list[str]:
    """Orígenes del frontend que pueden llamar a la API. Nunca "*": cualquier página abierta en el
    navegador podría aprobar operaciones en la API local."""
    origenes = [o.rstrip("/") for o in lista("CORS_ORIGENES", ("http://localhost:5173",))]
    validos = [o for o in origenes if o != "*" and o.startswith(("http://", "https://"))]
    if len(validos) != len(origenes):
        log.warning("CORS_ORIGENES tiene valores inválidos (se ignoran): solo orígenes http(s), nunca '*'")
    return validos or ["http://localhost:5173"]


# ---------------------------------------------------------------- Sesiones (backend/sesiones)


def auth_modo() -> str:
    """belo: cada petición trae el JWT de una sesión (login con Belo en el frontend). demo: sin login,
    un solo usuario con las rutas de siempre (simulador, pruebas). Por defecto sigue a BELO_MODO."""
    defecto = "demo" if belo_modo() == "simulado" else "belo"
    modo = texto("AUTH_MODO", defecto).lower()
    if modo not in {"belo", "demo"}:
        _invalido("AUTH_MODO", defecto)
        return defecto
    return modo


def ruta_sesiones() -> Path:
    """Llaves del módulo de sesiones cuando no vienen del entorno (solo desarrollo)."""
    return ruta_datos_global() / "sesiones"


def sesion_clave() -> str | None:
    """Clave Fernet para cifrar las delegaciones de Belo (SESION_CLAVE). None = se genera en datos/."""
    return _crudo("SESION_CLAVE")


def sesion_llave_privada() -> str | None:
    """PEM (o ruta a un .pem) de la llave RS256 con la que se firman los JWT de sesión."""
    crudo = _crudo("SESION_LLAVE_PRIVADA")
    if crudo and not crudo.startswith("-----BEGIN"):
        return ruta("SESION_LLAVE_PRIVADA", Path(crudo)).read_text("utf-8")
    return crudo.replace("\\n", "\n") if crudo else None


def sesion_minutos_acceso() -> float:
    """Vida del JWT de acceso. Corto: cerrar sesión lo invalida al instante, pero igual vence pronto."""
    return numero("SESION_MINUTOS_ACCESO", 15.0, minimo=1)


def sesion_dias_renovacion() -> float:
    """Vida del token de renovación del frontend (se renueva con cada uso)."""
    return numero("SESION_DIAS_RENOVACION", 30.0, minimo=0.01)


def belo_auth_url() -> str:
    """Servidor de autorización de Belo (OAuth): de ahí sale el token de cada persona."""
    return texto("BELO_AUTH_URL", "https://bifrost.belo.app").rstrip("/")


def belo_recurso() -> str:
    """El recurso protegido (aud de los tokens de Belo)."""
    return texto("BELO_RECURSO", "https://b2b.belo.app").rstrip("/")


# ---------------------------------------------------------------- LLM


def solo_del_agente(nombre: str, agente: str | None) -> str | None:
    """Solo <NOMBRE>_<AGENTE> (p. ej. MODELO_LLM_EXPLICADOR), sin caer en la general. "mi agente" → MI_AGENTE."""
    if not agente:
        return None
    return _crudo(f"{nombre}_{re.sub(r'\W+', '_', agente).strip('_').upper()}")


def por_agente(nombre: str, agente: str | None) -> str | None:
    """<NOMBRE>_<AGENTE> (p. ej. MODELO_LLM_EXPLICADOR) gana sobre <NOMBRE>."""
    return solo_del_agente(nombre, agente) or _crudo(nombre)


def llm_usar() -> str | None:
    """Interruptor rápido: "local" o "nube" eligen LLM_MODELO_LOCAL o LLM_MODELO_NUBE. Sin él, MODELO_LLM."""
    valor = _crudo("LLM_USAR")
    if valor is None:
        return None
    if valor.lower() in {"local", "nube"}:
        return valor.lower()
    _invalido("LLM_USAR", None)
    return None


def modelo_llm_general() -> str | None:
    """El modelo de todos los agentes: el que elige LLM_USAR o, sin interruptor, MODELO_LLM."""
    usar = llm_usar()
    if usar == "local":
        return _crudo("LLM_MODELO_LOCAL")
    if usar == "nube":
        return _crudo("LLM_MODELO_NUBE")
    return _crudo("MODELO_LLM")


def llm_timeout_por_defecto() -> float:
    return numero("LLM_TIMEOUT", 20.0, minimo=0.001)


def llm_reintentos() -> int:
    """Intentos del cliente del proveedor. 1 = sin reintentos (el respaldo cubre las fallas)."""
    return entero("LLM_REINTENTOS", 1, minimo=1, maximo=10)


def ollama_url() -> str:
    """Dónde corre Ollama (modelos locales, ``MODELO_LLM=ollama:<modelo>``)."""
    return texto("OLLAMA_URL", "http://localhost:11434").rstrip("/")


def ollama_contexto() -> int | None:
    """Tokens de contexto que se piden a Ollama. None = el de Ollama (suele ser corto para el planificador)."""
    return entero("OLLAMA_CONTEXTO", 0, minimo=0) or None


def ollama_razonar() -> bool | None:
    """Modo de pensar de los modelos que lo tienen (qwen3, deepseek-r1…). None = no se envía (el del modelo)."""
    return None if _crudo("OLLAMA_RAZONAR") is None else booleano("OLLAMA_RAZONAR", False)


def ollama_timeout() -> float:
    """Segundos máximos para un modelo local: tarda más que la nube y el primer uso lo carga en memoria."""
    return numero("OLLAMA_TIMEOUT", 120.0, minimo=0.001)


def explicador_cache() -> int:
    """Cuántas explicaciones redactadas por IA se guardan en memoria."""
    return entero("EXPLICADOR_CACHE", 256, minimo=0)


# ---------------------------------------------------------------- Belo


def belo_modo() -> str:
    """mcp: Belo real. simulado: solo para pruebas automáticas y desarrollo sin saldo."""
    modo = texto("BELO_MODO", "mcp").lower()
    if modo not in {"mcp", "simulado"}:
        _invalido("BELO_MODO", "mcp")
        return "mcp"
    return modo


def belo_mcp_url() -> str:
    return texto("BELO_MCP_URL", "https://b2b.belo.app/mcp")


def belo_mcp_segundos_llamada() -> float:
    return numero("BELO_MCP_SEGUNDOS_LLAMADA", 30.0, minimo=0.001)


def belo_archivo_tokens() -> Path:
    """Token local del modo demo/consola (de antes del login en el frontend). Con AUTH_MODO=belo no se usa."""
    return ruta("BELO_ARCHIVO_TOKENS", ruta_datos_global() / "belo_oauth.json")


def belo_cache_lecturas_segundos() -> float:
    """Cuántos segundos se reutiliza una lectura de Belo (saldos, alcancías, movimientos). 0 = nunca.
    Una escritura (cotizar o confirmar) borra lo guardado."""
    return numero("BELO_CACHE_LECTURAS_SEGUNDOS", 3.0, minimo=0)


def belo_verificar_segundos() -> float:
    """Cada cuántos segundos se revisa en Belo lo que espera a la persona. 0 = solo con POST /verificacion."""
    return numero("BELO_VERIFICAR_SEGUNDOS", 10.0, minimo=0)


def belo_revisar_ingresos_segundos() -> float:
    """Cada cuántos segundos se revisan los depósitos nuevos. 0 = solo con POST /ingresos/revisar."""
    return numero("BELO_REVISAR_INGRESOS_SEGUNDOS", 20.0, minimo=0)


def belo_ingresos_desde() -> str | None:
    return _crudo("BELO_INGRESOS_DESDE")


def belo_ingresos_margen() -> timedelta:
    """Margen al buscar depósitos: uno pendiente que se acredita después no se pierde."""
    return timedelta(hours=numero("BELO_INGRESOS_MARGEN_HORAS", 24.0, minimo=0))


TODAS_LAS_MONEDAS = ("USD", "USDC") + MONEDAS_LOCALES


def belo_monedas_de_ingreso() -> set[str]:
    """Qué depósitos cuentan como cobro. Vacío o sin definir: todas las monedas del mandato."""
    return set(lista("BELO_MONEDAS_INGRESO", TODAS_LAS_MONEDAS))


# ---------------------------------------------------------------- cotización


def cotizacion_url() -> str:
    return texto("BELO_PRECIOS_URL", "https://api.belo.app/public/price")


def cotizacion_cache_segundos() -> float:
    return numero("BELO_COTIZACION_CACHE_SEGUNDOS", 300.0, minimo=0)


def cotizacion_reintento_segundos() -> float:
    """Si la API de precios falló, cuánto esperar antes de volver a consultarla."""
    return numero("BELO_COTIZACION_REINTENTO_SEGUNDOS", 30.0, minimo=0)


def cotizacion_timeout() -> float:
    return numero("BELO_COTIZACION_TIMEOUT", 3.0, minimo=0.1)


def cotizacion_offline() -> bool:
    """true: usar la tasa de respaldo sin llamar a la API (demo sin internet)."""
    return booleano("BELO_COTIZACION_OFFLINE", False)


def historial_semilla() -> bool:
    """true: los agentes leen, además de los movimientos de Belo, tres meses de historial ficticio
    de Valentina (``belo/historial_semilla.json``). Solo lectura: nunca se toma como un ingreso nuevo."""
    return booleano("HISTORIAL_SEMILLA", False)


def meses_minimos_historial() -> int:
    """Meses con pago para tratar a un cliente como habitual y para comparar meses (consultor,
    simulador, cobros esperados). 2 en producción; 1 para probar la demo con poco historial."""
    return entero("MESES_MINIMOS_HISTORIAL", 2, minimo=1, maximo=12)


def permitir_cotizacion_respaldo() -> bool:
    """true: la tasa de respaldo se trata como confiable (por defecto, lo que dependa de ella pide aprobación)."""
    return booleano("PERMITIR_COTIZACION_RESPALDO", False)


RESPALDO_POR_DEFECTO = {
    "ARS": Decimal("1150.00"), "BRL": Decimal("5.50"), "COP": Decimal("3400.00"), "PEN": Decimal("3.40"),
    "MXN": Decimal("19.00"), "CLP": Decimal("1000.00"), "BOB": Decimal("11.70"),
}
RANGOS_POR_DEFECTO = {
    "ARS": (Decimal(300), Decimal(10000)), "BRL": (Decimal(2), Decimal(20)), "COP": (Decimal(1500), Decimal(10000)),
    "PEN": (Decimal("1.5"), Decimal(10)), "MXN": (Decimal(8), Decimal(50)), "CLP": (Decimal(400), Decimal(2500)),
    "BOB": (Decimal(5), Decimal(30)),
}


def cotizaciones_respaldo() -> dict[str, Decimal]:
    """Tasa de respaldo USD → moneda local (COTIZACION_RESPALDO_<MONEDA>). Solo si la API falla,
    siempre marcada como "respaldo"."""
    return {m: _decimal_positivo(f"COTIZACION_RESPALDO_{m}", d) for m, d in RESPALDO_POR_DEFECTO.items()}


def rangos_razonables() -> dict[str, tuple[Decimal, Decimal]]:
    """Rango razonable por moneda (COTIZACION_RANGO_<MONEDA>="300-10000"). Fuera de él, la
    cotización se considera anómala y lo que dependa de ella pide aprobación."""
    rangos = {}
    for moneda, defecto in RANGOS_POR_DEFECTO.items():
        nombre = f"COTIZACION_RANGO_{moneda}"
        crudo = _crudo(nombre)
        rango = defecto
        if crudo:
            try:
                minimo, maximo = (Decimal(p.strip()) for p in crudo.split("-", 1))
                if not (minimo.is_finite() and maximo.is_finite() and 0 < minimo < maximo):
                    raise InvalidOperation
                rango = (minimo, maximo)
            except (InvalidOperation, ValueError):
                _invalido(nombre, f"{defecto[0]}-{defecto[1]}")
        rangos[moneda] = rango
    return rangos


# ---------------------------------------------------------------- simulador


def simulador_ruta_estado() -> Path:
    return _ruta_del_usuario("SIMULADOR_RUTA_ESTADO", "belo_estado.json")


def simulador_vigencia_cotizacion() -> timedelta:
    return timedelta(minutes=numero("SIMULADOR_VIGENCIA_COTIZACION_MINUTOS", 15.0, minimo=0.01))


def simulador_vigencia_aprobacion() -> timedelta:
    return timedelta(minutes=numero("SIMULADOR_VIGENCIA_APROBACION_MINUTOS", 15.0, minimo=0.01))


def simulador_url_aprobacion() -> str:
    return texto("SIMULADOR_URL_APROBACION", "https://belo.simulado/aprobar").rstrip("/")
