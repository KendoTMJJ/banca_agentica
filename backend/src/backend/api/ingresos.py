"""Ingresos reales: un depósito en Belo arranca el flujo de agentes.

Se revisan los movimientos de Belo y cada depósito en dólares (USDT o USDC) ya acreditado se
registra UNA vez, por el id de su transacción. Lo dispara ``POST /ingresos/revisar`` y, si
BELO_REVISAR_INGRESOS_SEGUNDOS > 0, un chequeo periódico al levantar la API.
"""

import logging
import re
import threading
from datetime import datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import config
from backend.api.dependencias import BeloDep, Flujo, FlujoDep
from backend.api.flujo_ingreso import RespuestaIngreso, iniciar_flujo_de_ingreso
from backend.core.ingresos import (
    obtener_ingreso_por_referencia,
    registrar_ingreso,
    ultimo_ingreso_externo,
)

log = logging.getLogger("backend.api.ingresos")
router = APIRouter(prefix="/ingresos", tags=["ingresos"])

CENTAVOS = Decimal("0.01")


def monedas_de_ingreso() -> set[str]:
    """Qué depósitos cuentan como ingreso (BELO_MONEDAS_INGRESO; por defecto USD y USDC)."""
    return config.belo_monedas_de_ingreso()


class ResultadoRevision(BaseModel):
    nuevos: list[RespuestaIngreso]
    revisados: int
    ignorados: int   # entrantes en otra moneda o sin monto válido


def _limpiar(texto: str | None, maximo: int = 100) -> str:
    """Viene de Belo (nombre de quien envía): se guarda como dato, en una línea y acotado."""
    limpio = re.sub(r"\s+", " ", re.sub(r"[<>`]", "", texto or "")).strip()
    return limpio[:maximo] or "Depósito en Belo"


def _monto(valor) -> Decimal | None:
    """Los montos de Belo llegan como texto decimal: nunca float."""
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return numero if numero.is_finite() else None


def _desde() -> str:
    configurado = config.belo_ingresos_desde()
    if configurado:
        return configurado
    base = ultimo_ingreso_externo() or datetime.now(config.zona_horaria()).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return (base - config.belo_ingresos_margen()).isoformat()


def revisar_ingresos(belo, flujo: Flujo) -> ResultadoRevision:
    if not hasattr(belo, "obtener_movimientos"):
        raise HTTPException(status_code=501, detail="Este cliente de Belo no permite leer movimientos")
    movimientos = belo.obtener_movimientos(desde=_desde(), limite=100)
    nuevos, ignorados = [], 0
    for mov in reversed(movimientos):                       # del más viejo al más nuevo
        if not mov.get("entrante") or mov.get("estado") != "completada" or not mov.get("id"):
            continue
        monto = _monto(mov.get("monto"))
        if mov.get("moneda") not in monedas_de_ingreso() or monto is None or monto < CENTAVOS:
            ignorados += 1
            continue
        if obtener_ingreso_por_referencia(mov["id"]) is not None:
            continue                                        # ya registrado: no se reparte dos veces
        repartible = monto.quantize(CENTAVOS, rounding=ROUND_DOWN)
        descripcion = f"Depósito en Belo ({mov.get('codigo_belo') or mov['moneda']})"
        if repartible != monto:
            descripcion += f": recibido {monto}, se reparte sobre {repartible}"
        ingreso = registrar_ingreso(repartible, mov["moneda"], _limpiar(mov.get("contraparte")), descripcion,
                                    referencia_externa=mov["id"])
        nuevos.append(iniciar_flujo_de_ingreso(flujo, ingreso))
    return ResultadoRevision(nuevos=nuevos, revisados=len(movimientos), ignorados=ignorados)


@router.post("/revisar", response_model=ResultadoRevision)
def revisar(belo: BeloDep, flujo: FlujoDep):
    """Busca depósitos nuevos en Belo y arranca el flujo de cada uno. Seguro de repetir."""
    return revisar_ingresos(belo, flujo)


# ---------------------------------------------------------------- chequeo periódico


class Vigia:
    """Revisa los ingresos cada N segundos en un hilo aparte. Un error no lo detiene."""

    def __init__(self, obtener_belo, obtener_flujo, segundos: float) -> None:
        self._obtener_belo, self._obtener_flujo, self._segundos = obtener_belo, obtener_flujo, segundos
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def _ciclo(self) -> None:
        while not self._parar.wait(self._segundos):
            try:
                resultado = revisar_ingresos(self._obtener_belo(), self._obtener_flujo())
                if resultado.nuevos:
                    log.info("Ingresos nuevos en Belo: %d", len(resultado.nuevos))
            except Exception as error:  # noqa: BLE001 - el vigía sigue; se reintenta en el próximo ciclo
                log.warning("No se pudieron revisar los ingresos (%s)", type(error).__name__)

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._ciclo, name="vigia-ingresos", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self._hilo is not None:
            self._hilo.join(timeout=5)
