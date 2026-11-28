"""API de la banca agéntica.

Correr (desde backend/):  uv run backend      (host, puerto y recarga salen de backend/.env)
Documentación interactiva: http://<API_HOST>:<API_PUERTO>/docs
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend import (
    config,  # primero: carga backend/.env antes que cualquier otro módulo
)
from backend.api import consultas, demo, explicaciones, flujos, ingresos, operaciones
from backend.api import dependencias as deps
from backend.api.errores import registrar_manejadores
from backend.core.db import inicializar_bd
from backend.core.reconciliacion import recuperar_al_arrancar


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    inicializar_bd()
    # Ordena lo que quedó a medias si el servidor se cortó (nunca reintenta a ciegas).
    try:
        recuperar_al_arrancar(deps.obtener_cliente_belo())
    except Exception:  # noqa: BLE001 - sin Belo igual se puede consultar; se reintenta al reconciliar
        deps.log.exception("No se pudo completar la recuperación al arrancar")
    # Con Belo real, un vigía revisa los depósitos cada N segundos (BELO_REVISAR_INGRESOS_SEGUNDOS; 0 = apagado).
    vigia = None
    segundos = config.belo_revisar_ingresos_segundos()
    if segundos > 0 and hasattr(deps.obtener_cliente_belo(), "obtener_movimientos"):
        vigia = ingresos.Vigia(deps.obtener_cliente_belo,
                               deps.obtener_flujo, segundos)
        vigia.iniciar()
    yield
    if vigia is not None:
        vigia.detener()


app = FastAPI(
    title="Banca agéntica",
    description="Agente financiero con mandato: la IA decide el plan, el motor garantiza los límites, "
                "la persona aprueba lo que se sale de ellos.",
    version="0.1.0",
    lifespan=ciclo_de_vida,
)

def origenes_cors() -> list[str]:
    """Orígenes del frontend que pueden llamar a la API (CORS_ORIGENES en backend/.env, nunca "*")."""
    return config.origenes_cors()


app.add_middleware(
    CORSMiddleware,
    allow_origins=origenes_cors(),
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["*"],
)
registrar_manejadores(app)
app.include_router(operaciones.router)
app.include_router(consultas.router)
app.include_router(flujos.router)
app.include_router(explicaciones.router)
app.include_router(ingresos.router)
app.include_router(demo.router)


@app.get("/salud", tags=["sistema"])
def salud():
    return {"estado": "ok", "grafo_conectado": not getattr(deps.obtener_flujo(), "provisional", False)}
