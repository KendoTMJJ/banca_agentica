"""Traducción de los errores del núcleo a respuestas HTTP con mensajes claros."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.belo import ErrorBeloNoDisponible
from backend.core.modelos import (
    ClaveReutilizada,
    OperacionInvalida,
    OperacionNoEncontrada,
    TransicionInvalida,
)

ESTADOS_HTTP = {
    OperacionNoEncontrada: 404,
    TransicionInvalida: 409,   # p. ej. aprobar algo ya decidido
    OperacionInvalida: 409,    # p. ej. aprobar un pago que sería duplicado
    ClaveReutilizada: 409,
    ErrorBeloNoDisponible: 503,
}


def registrar_manejadores(app: FastAPI) -> None:
    for tipo, estado in ESTADOS_HTTP.items():
        app.add_exception_handler(tipo, _manejador(estado))


def _manejador(estado: int):
    async def manejar(_: Request, error: Exception) -> JSONResponse:
        detalle = str(error) if estado != 404 else f"No existe la operación {error}"
        return JSONResponse(status_code=estado, content={"detail": detalle})

    return manejar
