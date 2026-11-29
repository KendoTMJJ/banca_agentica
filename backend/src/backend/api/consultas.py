"""Lecturas para el frontend: saldos, cotización, bitácora y el mandato (reglas)."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.api.dependencias import BeloDep
from backend.belo.cotizaciones import TOKEN_LOCAL, cotizaciones_en
from backend.core.bitacora import listar_eventos
from backend.core.decision import obtener_cotizaciones
from backend.core.modelos import EventoBitacora, Moneda, Reglas, Saldo
from backend.core.reglas import guardar_reglas, mandato_configurado, obtener_reglas

router = APIRouter(tags=["consultas"])


class CotizacionVista(BaseModel):
    par: str
    tasa: Decimal
    fuente: str          # "api" | "respaldo" | "sin_metodo" | "invalida"
    confiable: bool      # si es False, lo que dependa de ella pide aprobación
    moneda_local: Moneda


@router.get("/saldos", response_model=list[Saldo])
def saldos(belo: BeloDep):
    """503 si Belo no responde."""
    return [Saldo(**s) for s in belo.obtener_saldos()]


class AlcanciaVista(BaseModel):
    id: str
    nombre: str | None = None
    moneda: str | None = None
    saldo: str | None = None
    rendimiento: str | None = None
    uso: Literal["impuestos", "ahorro"] | None = None   # para qué la usa el mandato, si la usa
    bolsillo: str | None = None   # nombre del apartado que la usa (obligación o bolsillo)


@router.get("/alcancias", response_model=list[AlcanciaVista])
def alcancias(belo: BeloDep):
    """Las alcancías de Belo (para elegir en el mandato), marcando cuáles usa. 503 si Belo no responde."""
    ingresos = obtener_reglas().ingresos
    usos = {o.alcancia: "impuestos" for o in ingresos.obligaciones} | {b.alcancia: "ahorro" for b in ingresos.bolsillos}
    bolsillos = {o.alcancia: o.nombre for o in ingresos.obligaciones} | {b.alcancia: b.nombre for b in ingresos.bolsillos}
    return [AlcanciaVista(id=str(a.get("id")), nombre=a.get("nombre"), moneda=a.get("moneda"),
                          saldo=None if a.get("saldo") is None else str(a.get("saldo")),
                          rendimiento=a.get("rendimiento"), uso=usos.get(str(a.get("id"))),
                          bolsillo=bolsillos.get(str(a.get("id"))))
            for a in belo.obtener_alcancias()]


@router.get("/cotizacion", response_model=CotizacionVista)
def cotizacion(belo: BeloDep):
    """Cotización USD → moneda local del mandato, con su fuente."""
    moneda = obtener_reglas().moneda_local
    c = obtener_cotizaciones(belo, moneda)
    par, tasa = next(iter(c.cotizaciones.items()))
    return CotizacionVista(par=par, tasa=tasa, fuente=c.fuente, confiable=c.confiable, moneda_local=moneda)


class CotizacionActivo(BaseModel):
    activo: str                  # "USDT", "ARGt"…
    nombre: str                  # "Dólar digital"
    vendes: str | None           # lo que recibes al vender 1 activo, en la moneda local
    compras: str | None          # lo que pagas al comprar 1 activo
    diferencia_pct: str | None   # cuánto más caro se compra que se vende (el margen de Belo)


class CotizacionesVista(BaseModel):
    moneda_local: Moneda
    token: str                   # cómo la llama Belo: COLt, ARGt…
    fuente: str                  # "api" | "respaldo"
    fecha: str
    cotizaciones: list[CotizacionActivo]


def moneda_de_la_cuenta(belo) -> Moneda:
    """La moneda local para mostrar: la del mandato si la persona lo configuró; si no, la moneda local
    en la que más saldo tiene en Belo (en vez de suponer ARS). Si Belo no responde, la del mandato."""
    reglas = obtener_reglas()
    if mandato_configurado():
        return reglas.moneda_local
    try:
        locales = [s for s in (Saldo(**x) for x in belo.obtener_saldos())
                   if s.moneda.value in TOKEN_LOCAL and s.disponible > 0]
    except Exception:  # noqa: BLE001 — sin saldos, la del mandato
        return reglas.moneda_local
    return max(locales, key=lambda s: s.disponible).moneda if locales else reglas.moneda_local


@router.get("/cotizaciones", response_model=CotizacionesVista)
def cotizaciones(belo: BeloDep, moneda: Moneda | None = None):
    """Cuánto cuesta cada activo (USDT, USDC, monedas de la región) en la moneda local: "Vendes a" y
    "Compras a", como en la app de Belo. Sin ``moneda``: la de la cuenta (ver moneda_de_la_cuenta)."""
    local = moneda or moneda_de_la_cuenta(belo)
    if local.value not in TOKEN_LOCAL:
        raise HTTPException(status_code=422, detail="Elige una moneda local (ARS, BRL, COP, PEN, MXN, CLP o BOB)")
    return cotizaciones_en(local.value)


@router.get("/bitacora", response_model=list[EventoBitacora])
def bitacora(limite: Annotated[int, Query(ge=1, le=500)] = 50, operacion_id: str | None = None):
    """Más reciente primero."""
    return listar_eventos(limite=limite, operacion_id=operacion_id)


@router.get("/reglas", response_model=Reglas)
def ver_reglas():
    return obtener_reglas()


class EstadoMandato(BaseModel):
    configurado: bool   # False: nunca lo guardó; GET /reglas devuelve los valores de la demo


@router.get("/reglas/estado", response_model=EstadoMandato)
def estado_del_mandato():
    """Si la persona ya configuró su mandato (para el onboarding)."""
    return EstadoMandato(configurado=mandato_configurado())


@router.put("/reglas", response_model=Reglas)
def cambiar_reglas(reglas: Reglas):
    """Solo la persona cambia su mandato. 422 si no es coherente (rangos, monedas, comercios…)."""
    return guardar_reglas(reglas)
