"""Facturas: la persona sube una factura y el agente la lee, la contrasta y prepara el pago."""

from fastapi import APIRouter, HTTPException

from backend.agentes.facturas import (
    AnalisisFactura,
    FacturaEntrada,
    FacturaNoProcesable,
    listar_facturas,
    procesar_factura,
)
from backend.api.dependencias import BeloDep

router = APIRouter(prefix="/facturas", tags=["facturas"])


@router.post("", response_model=AnalisisFactura)
def subir_factura(cuerpo: FacturaEntrada, belo: BeloDep):
    """Texto o imagen (base64) de la factura; o ``comercio`` + ``monto`` a mano si la IA no está.

    Devuelve lo que encontró (monto, lo habitual, si es inusual, si ya estaba pagada) y la
    operación de pago que decidió el motor, si se propuso. 422 si no es un gasto fijo del mandato.
    """
    try:
        return procesar_factura(cuerpo, belo)
    except FacturaNoProcesable as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("", response_model=list[AnalisisFactura])
def ver_facturas(limite: int = 30):
    """Las facturas leídas (más recientes primero), con el estado actual de su pago."""
    return listar_facturas(max(1, min(limite, 100)))
