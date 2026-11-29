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
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend import config, contexto
from backend.api.dependencias import BeloDep, Flujo, FlujoDep
from backend.api.dependencias import usuarios_para_vigias as _usuarios
from backend.api.flujo_ingreso import (
    RespuestaIngreso,
    iniciar_flujo_de_ingreso,
    thread_id_de_ingreso,
)
from backend.core import conciliaciones
from backend.core.ingresos import (
    SIN_NOMBRE,
    listar_ingresos,
    obtener_ingreso,
    obtener_ingreso_por_referencia,
    registrar_ingreso,
    ultimo_ingreso_externo,
)
from backend.core.modelos import Ingreso

log = logging.getLogger("backend.api.ingresos")
router = APIRouter(prefix="/ingresos", tags=["ingresos"])

CENTAVOS = Decimal("0.01")


def monedas_de_ingreso() -> set[str]:
    """Qué depósitos cuentan como ingreso: lo que pide BELO_MONEDAS_INGRESO (por defecto, todas) y que
    el agente sepa repartir. Así nunca se registra un cobro que después no puede tener flujo."""
    from backend.agentes.ingresos import MONEDAS_DE_INGRESO
    pedidas = config.belo_monedas_de_ingreso()
    procesables = {m.value for m in MONEDAS_DE_INGRESO}
    if pedidas - procesables:
        log.warning("BELO_MONEDAS_INGRESO pide monedas que el agente no procesa: %s", sorted(pedidas - procesables))
    return pedidas & procesables


class ResultadoRevision(BaseModel):
    nuevos: list[RespuestaIngreso]
    revisados: int
    ignorados: int   # entrantes en otra moneda o sin monto válido


def _limpiar(texto: str | None, maximo: int = 100) -> str:
    """Viene de Belo (nombre de quien envía): se guarda como dato, en una línea y acotado."""
    limpio = re.sub(r"\s+", " ", re.sub(r"[<>`]", "", texto or "")).strip()
    return limpio[:maximo] or SIN_NOMBRE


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


def _sugerir_cliente(ingreso, belo) -> None:
    """Belo no dice quién pagó: el conciliador sugiere el cliente. Si falla, la persona lo nombra igual."""
    try:
        from backend.agentes.conciliador import sugerir_y_guardar
        sugerir_y_guardar(ingreso, belo)
    except Exception as error:  # noqa: BLE001 — sin sugerencia el cobro queda para conciliar a mano
        log.warning("No se pudo sugerir el cliente del ingreso %s (%s)", ingreso.id, type(error).__name__)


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
        # Quién pagó: un belotag ya conocido manda; si no, el nombre que da Belo (y se recuerda).
        belotag = _limpiar(mov.get("contraparte_belotag"), 60) if mov.get("contraparte_belotag") else None
        nombre = _limpiar(mov.get("contraparte"))
        cliente = conciliaciones.cliente_por_belotag(belotag) or nombre
        if belotag and nombre != SIN_NOMBRE and not conciliaciones.cliente_por_belotag(belotag):
            conciliaciones.recordar_belotag(belotag, nombre)
        ingreso = registrar_ingreso(repartible, mov["moneda"], cliente, descripcion, referencia_externa=mov["id"])
        if belotag:
            conciliaciones.guardar_belotag_de_ingreso(ingreso.id, belotag)
        if ingreso.cliente == SIN_NOMBRE:
            _sugerir_cliente(ingreso, belo)   # antes del flujo: el planificador ya tiene el contexto
        nuevos.append(iniciar_flujo_de_ingreso(flujo, ingreso))
    return ResultadoRevision(nuevos=nuevos, revisados=len(movimientos), ignorados=ignorados)


class ClienteConciliado(BaseModel):
    cliente: str | None
    estado: str                 # "sugerida" | "confirmada"
    confianza: str | None = None


class IngresoVista(BaseModel):
    """Un cobro: quién (si se sabe), cuánto, cuándo y su flujo."""

    ingreso: Ingreso
    thread_id: str               # el flujo de agentes de este cobro (GET /flujos/{thread_id})
    desde_belo: bool             # vino de un depósito real de Belo (si no, de la demo)
    conciliacion: ClienteConciliado | None = None   # Belo no dice quién pagó: sugerido o confirmado


def _vista(ingreso: Ingreso) -> IngresoVista:
    c = conciliaciones.obtener(ingreso.id)
    return IngresoVista(ingreso=ingreso, thread_id=thread_id_de_ingreso(ingreso.id),
                        desde_belo=ingreso.referencia_externa is not None,
                        conciliacion=ClienteConciliado(cliente=c.cliente, estado=c.estado, confianza=c.confianza)
                        if c else None)


@router.get("", response_model=list[IngresoVista])
def listar(limite: Annotated[int, Query(ge=1, le=200)] = 50):
    """Los cobros registrados, más recientes primero."""
    return [_vista(i) for i in listar_ingresos(limite)]


@router.get("/{ingreso_id}", response_model=IngresoVista)
def ver(ingreso_id: str):
    """Un cobro. 404 si no existe."""
    ingreso = obtener_ingreso(ingreso_id)
    if ingreso is None:
        raise HTTPException(status_code=404, detail="No existe ese cobro")
    return _vista(ingreso)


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
            for usuario in _usuarios():
                if self._parar.is_set():
                    return
                # Cada persona en su contexto: su Belo (con su delegación), su base y sus flujos.
                with contexto.como_usuario(usuario):
                    try:
                        resultado = revisar_ingresos(self._obtener_belo(), self._obtener_flujo())
                        if resultado.nuevos:
                            log.info("Ingresos nuevos en Belo: %d", len(resultado.nuevos))
                    except Exception as error:  # noqa: BLE001 - el vigía sigue con la siguiente persona
                        log.warning("No se pudieron revisar los ingresos (%s)", type(error).__name__)

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._ciclo, name="vigia-ingresos", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self._hilo is not None:
            self._hilo.join(timeout=5)
