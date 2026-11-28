"""Cotización USD → moneda local (7 países de LatAm) desde la API pública de Belo, con respaldo explícito.

- Fuente principal: https://api.belo.app/public/price. Para cada moneda local se usa el par
  USDC contra la stablecoin de Twin de ese país (USDC/BRAt, USDC/COLt…; en Argentina USDC/ARS,
  que cotiza igual que USDC/ARGt). Precio bid: lo que Belo paga al vender USD por la moneda local.
- Si la API falla, tarda o responde algo inválido: respaldo fijo, marcado fuente="respaldo".
  El núcleo NO lo trata como confiable salvo que el equipo lo permita explícitamente.
- Se guarda en memoria unos minutos para no consultar en cada operación.
- BELO_COTIZACION_OFFLINE=true fuerza el respaldo (sin internet en la demo, pruebas).

Solo lectura pública: no envía datos de la persona ni credenciales.
"""

import json
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from backend import config

PARES_BELO = {
    ("USD", "ARS"): "USDC/ARS",   # Argentina · ARGt
    ("USD", "BRL"): "USDC/BRAt",  # Brasil
    ("USD", "COP"): "USDC/COLt",  # Colombia
    ("USD", "PEN"): "USDC/PERt",  # Perú
    ("USD", "MXN"): "USDC/MEXt",  # México
    ("USD", "CLP"): "USDC/CHLt",  # Chile
    ("USD", "BOB"): "USDC/BOLt",  # Bolivia
}


def _respaldo_por_par() -> dict[tuple[str, str], Decimal]:
    """Tasas de respaldo (COTIZACION_RESPALDO_<MONEDA> en backend/.env). Siempre se marcan
    fuente="respaldo" y el núcleo no las trata como confiables salvo PERMITIR_COTIZACION_RESPALDO=true."""
    return {("USD", moneda): tasa for moneda, tasa in config.cotizaciones_respaldo().items()}


RESPALDO = _respaldo_por_par()   # compatibilidad: el valor al arrancar


def consultar_api_precios() -> list[dict]:
    url = config.cotizacion_url()
    if not url.startswith("https://"):
        raise ValueError("BELO_PRECIOS_URL debe ser https")
    pedido = urllib.request.Request(url, headers={"User-Agent": "banca-agentica-hackathon"})  # noqa: S310
    # Seguro: la URL sale de la configuración del equipo (https), no de datos externos.
    with urllib.request.urlopen(pedido, timeout=config.cotizacion_timeout()) as respuesta:  # noqa: S310
        return json.loads(respuesta.read().decode("utf-8"))


def _modo_offline() -> bool:
    return config.cotizacion_offline()


class FuenteCotizaciones:
    """Guarda la TABLA COMPLETA de precios de Belo: una sola consulta sirve para los 7 países.

    La API limita la frecuencia (responde 429 si se la llama seguido), así que nunca se
    consulta una vez por país. Si la consulta falla, no se reintenta durante unos segundos.
    """

    def __init__(self, consultar: Callable[[], list[dict]] = consultar_api_precios,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._consultar, self._reloj = consultar, reloj
        self._candado = threading.Lock()
        self._tabla: tuple[float, dict[str, dict]
                           ] | None = None  # (vence, pairCode → fila)
        self._fallo_hasta = 0.0

    def obtener(self, de: str, a: str) -> dict:
        par = (de.upper(), a.upper())
        if par not in PARES_BELO:
            raise ValueError(f"Par no soportado: {de}-{a}")
        with self._candado:
            tabla = self._tabla_vigente()
        cotizacion = self._desde_tabla(
            tabla, par) if tabla is not None else None
        return cotizacion or self._respaldo(par)

    def _tabla_vigente(self) -> dict[str, dict] | None:
        ahora = self._reloj()
        if self._tabla and ahora < self._tabla[0]:
            return self._tabla[1]
        if _modo_offline() or ahora < self._fallo_hasta:
            return None
        try:
            precios = self._consultar()
            tabla: dict[str, dict] = {}
            for fila in precios:
                if isinstance(fila, dict) and isinstance(fila.get("pairCode"), str):
                    # la API repite pares: vale la primera fila
                    tabla.setdefault(fila["pairCode"], fila)
        except (OSError, ValueError, TypeError, AttributeError):
            # caída, timeout, 429, JSON roto
            self._fallo_hasta = ahora + config.cotizacion_reintento_segundos()
            return None
        self._tabla = (ahora + config.cotizacion_cache_segundos(), tabla)
        return tabla

    def _desde_tabla(self, tabla: dict[str, dict], par: tuple[str, str]) -> dict | None:
        fila = tabla.get(PARES_BELO[par])
        try:
            tasa = Decimal(str(fila["bid"])).quantize(Decimal("0.01"))
        except (TypeError, KeyError, InvalidOperation):
            return None  # par ausente o número inválido
        if not tasa.is_finite() or tasa <= 0:
            return None
        return self._armar(par, tasa, "api")

    def _respaldo(self, par: tuple[str, str]) -> dict:
        return self._armar(par, RESPALDO[par], "respaldo")

    @staticmethod
    def _armar(par: tuple[str, str], tasa: Decimal, fuente: str) -> dict:
        return {
            "de": par[0], "a": par[1], "tasa": str(tasa), "fuente": fuente,
            "par_belo": PARES_BELO[par], "precio": "bid",
            "fecha": datetime.now(UTC).isoformat(),
        }


fuente_cotizaciones = FuenteCotizaciones()
