"""Lecturas para el frontend: saldos, cotización, bitácora y el mandato (reglas)."""

from decimal import Decimal
from typing import Annotated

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
