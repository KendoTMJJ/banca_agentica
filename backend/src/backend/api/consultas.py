"""Lecturas para el frontend: saldos, cotización, bitácora y el mandato (reglas)."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from backend.api.dependencias import BeloDep
from backend.core.bitacora import listar_eventos
from backend.core.decision import obtener_cotizaciones
from backend.core.modelos import EventoBitacora, Moneda, Reglas, Saldo
from backend.core.reglas import guardar_reglas, obtener_reglas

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


@router.get("/alcancias", response_model=list[AlcanciaVista])
def alcancias(belo: BeloDep):
    """Las alcancías de Belo (para elegir en el mandato), marcando cuáles usa. 503 si Belo no responde."""
    ingresos = obtener_reglas().ingresos
    usos = {ingresos.alcancia_impuestos: "impuestos", ingresos.alcancia_ahorro: "ahorro"}
    return [AlcanciaVista(id=str(a.get("id")), nombre=a.get("nombre"), moneda=a.get("moneda"),
                          saldo=None if a.get("saldo") is None else str(a.get("saldo")),
                          rendimiento=a.get("rendimiento"), uso=usos.get(str(a.get("id"))))
            for a in belo.obtener_alcancias()]


@router.get("/cotizacion", response_model=CotizacionVista)
def cotizacion(belo: BeloDep):
    """Cotización USD → moneda local del mandato, con su fuente."""
    moneda = obtener_reglas().moneda_local
    c = obtener_cotizaciones(belo, moneda)
    par, tasa = next(iter(c.cotizaciones.items()))
    return CotizacionVista(par=par, tasa=tasa, fuente=c.fuente, confiable=c.confiable, moneda_local=moneda)


@router.get("/bitacora", response_model=list[EventoBitacora])
def bitacora(limite: Annotated[int, Query(ge=1, le=500)] = 50, operacion_id: str | None = None):
    """Más reciente primero."""
    return listar_eventos(limite=limite, operacion_id=operacion_id)


@router.get("/reglas", response_model=Reglas)
def ver_reglas():
    return obtener_reglas()


@router.put("/reglas", response_model=Reglas)
def cambiar_reglas(reglas: Reglas):
    """Solo la persona cambia su mandato. 422 si no es coherente (rangos, monedas, comercios…)."""
    return guardar_reglas(reglas)
