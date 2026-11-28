"""Cotización USD → ARS desde la API pública de Belo, con respaldo explícito.

- Fuente principal: https://api.belo.app/public/price, par USDC/ARS (el "dólar digital"),
  precio bid: lo que Belo paga al vender USD por ARS.
- Si la API falla, tarda o responde algo inválido: respaldo fijo, marcado fuente="respaldo".
  El núcleo NO lo trata como confiable salvo que el equipo lo permita explícitamente.
- Se guarda en memoria unos minutos para no consultar en cada operación.
- BELO_COTIZACION_OFFLINE=true fuerza el respaldo (sin internet en la demo, pruebas).

Solo lectura pública: no envía datos de la persona ni credenciales.
"""

import json
import os
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

URL_PRECIOS = "https://api.belo.app/public/price"
PARES_BELO = {("USD", "ARS"): "USDC/ARS"}
RESPALDO = {("USD", "ARS"): Decimal("1150.00")}
SEGUNDOS_CACHE_API = 300
SEGUNDOS_CACHE_RESPALDO = 30  # si la API falló, se reintenta pronto
SEGUNDOS_TIMEOUT = 3


def consultar_api_precios() -> list[dict]:
    pedido = urllib.request.Request(URL_PRECIOS, headers={"User-Agent": "banca-agentica-hackathon"})
    # Seguro: URL fija https del código, no viene de datos externos.
    with urllib.request.urlopen(pedido, timeout=SEGUNDOS_TIMEOUT) as respuesta:  # noqa: S310
        return json.loads(respuesta.read().decode("utf-8"))


def _modo_offline() -> bool:
    return os.getenv("BELO_COTIZACION_OFFLINE", "false").strip().lower() in {"1", "true", "si", "sí"}


class FuenteCotizaciones:
    def __init__(self, consultar: Callable[[], list[dict]] = consultar_api_precios,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._consultar, self._reloj = consultar, reloj
        self._candado = threading.Lock()
        self._cache: dict[tuple[str, str], tuple[float, dict]] = {}

    def obtener(self, de: str, a: str) -> dict:
        par = (de.upper(), a.upper())
        if par not in PARES_BELO:
            raise ValueError(f"Par no soportado: {de}-{a}")
        with self._candado:
            guardado = self._cache.get(par)
            if guardado and self._reloj() < guardado[0]:
                return dict(guardado[1])
            cotizacion = self._desde_api(par)
            if cotizacion is None:
                cotizacion = self._respaldo(par)
            duracion = SEGUNDOS_CACHE_API if cotizacion["fuente"] == "api" else SEGUNDOS_CACHE_RESPALDO
            self._cache[par] = (self._reloj() + duracion, cotizacion)
            return dict(cotizacion)

    def _desde_api(self, par: tuple[str, str]) -> dict | None:
        if _modo_offline():
            return None
        try:
            precios = self._consultar()
            fila = next(p for p in precios if p.get("pairCode") == PARES_BELO[par])
            tasa = Decimal(str(fila["bid"])).quantize(Decimal("0.01"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, InvalidOperation):
            return None  # caída, timeout, JSON roto, forma inesperada, par ausente o número inválido
        if tasa <= 0:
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
