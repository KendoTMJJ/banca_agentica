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


    # ------------------------------------------------ varias cotizaciones (sección "Cotizaciones")

    def tabla_actual(self) -> dict[str, dict] | None:
        """La tabla completa de precios (la misma consulta cacheada). None si Belo no responde."""
        with self._candado:
            return self._tabla_vigente()


# Moneda local → su stablecoin en Belo (la que ve la persona en la app: "3.441,24 COLt").
TOKEN_LOCAL = {"ARS": "ARGt", "BRL": "BRAt", "COP": "COLt", "PEN": "PERt", "MXN": "MEXt", "CLP": "CHLt", "BOB": "BOLt"}
# Lo que se cotiza, en el orden en que lo muestra la app: dólares digitales primero.
ACTIVOS = (("USDT", "Dólar digital"), ("USDC", "USD Coin"), ("ARGt", "Peso argentino"), ("BRAt", "Real brasileño"),
           ("MEXt", "Peso mexicano"), ("CHLt", "Peso chileno"), ("COLt", "Peso colombiano"), ("PERt", "Sol peruano"),
           ("BOLt", "Boliviano"))


def _decimal(valor) -> Decimal | None:
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return numero if numero.is_finite() and numero > 0 else None


def _redondear(valor: Decimal) -> str:
    return str(valor.quantize(Decimal("0.0001") if valor < 1 else Decimal("0.01")))


def precio_en(tabla: dict[str, dict], activo: str, token: str) -> tuple[Decimal, Decimal] | None:
    """(vendes, compras): cuántos ``token`` recibes al vender 1 ``activo`` y cuántos pagas al comprarlo.

    Con el par directo ``activo/token`` es (bid, ask). Si solo existe el inverso ``token/activo``,
    vender 1 activo da 1/ask y comprarlo cuesta 1/bid.
    """
    directo = tabla.get(f"{activo}/{token}")
    if directo:
        bid, ask = _decimal(directo.get("bid")), _decimal(directo.get("ask"))
        if bid and ask:
            return bid, ask
    inverso = tabla.get(f"{token}/{activo}")
    if inverso:
        bid, ask = _decimal(inverso.get("bid")), _decimal(inverso.get("ask"))
        if bid and ask:
            return Decimal(1) / ask, Decimal(1) / bid
    return None


def cotizaciones_en(moneda_local: str, fuente: "FuenteCotizaciones | None" = None) -> dict:
    """Lo que cuesta cada activo en la moneda local, como la sección "Cotizaciones" de la app de Belo.

    Sin la API de Belo (caída u offline) queda solo el dólar, con la tasa de respaldo, marcado así.
    """
    fuente = fuente or fuente_cotizaciones
    moneda_local = moneda_local.upper()
    token = TOKEN_LOCAL.get(moneda_local)
    if token is None:
        raise ValueError(f"Moneda local no soportada: {moneda_local}")
    tabla = None if _modo_offline() else fuente.tabla_actual()
    filas = []
    if tabla:
        for activo, nombre in ACTIVOS:
            if activo == token:
                continue
            precio = precio_en(tabla, activo, token)
            if precio is None:
                continue
            vendes, compras = precio
            filas.append({"activo": activo, "nombre": nombre, "vendes": _redondear(vendes), "compras": _redondear(compras),
                          "diferencia_pct": str(((compras - vendes) / vendes * 100).quantize(Decimal("0.01")))})
    if not filas:
        respaldo = RESPALDO.get(("USD", moneda_local))
        filas = [{"activo": "USDT", "nombre": "Dólar digital", "vendes": _redondear(respaldo) if respaldo else None,
                  "compras": None, "diferencia_pct": None}] if respaldo else []
        return {"moneda_local": moneda_local, "token": token, "fuente": "respaldo",
                "fecha": datetime.now(UTC).isoformat(), "cotizaciones": filas}
    return {"moneda_local": moneda_local, "token": token, "fuente": "api",
            "fecha": datetime.now(UTC).isoformat(), "cotizaciones": filas}


fuente_cotizaciones = FuenteCotizaciones()
