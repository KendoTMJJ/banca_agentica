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
from backend.api import (
    conciliacion,
    consultas,
    demo,
    explicaciones,
    facturas,
    flujos,
    ingresos,
    inteligencia,
    operaciones,
    verificacion,
)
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
    # Otro vigía cierra lo que espera a la persona en Belo y reanuda los flujos (BELO_VERIFICAR_SEGUNDOS).
    verificador = None
    if config.belo_verificar_segundos() > 0:
        verificador = verificacion.Vigia(deps.obtener_cliente_belo, deps.obtener_flujo,
                                         config.belo_verificar_segundos())
        verificador.iniciar()
    yield
    for hilo in (vigia, verificador):
        if hilo is not None:
            hilo.detener()
    belo = deps.obtener_cliente_belo()
    if hasattr(belo, "cerrar"):
        belo.cerrar()   # la sesión MCP con Belo real cierra en orden


app = FastAPI(
    title="Banca agéntica",
    description="BIA (belo intelligent assistant), con tus reglas: la IA decide el plan, el motor garantiza los límites, "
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
app.include_router(facturas.router)
app.include_router(verificacion.router)
app.include_router(inteligencia.router)
app.include_router(conciliacion.router)


@app.get("/salud", tags=["sistema"])
def salud():
    """``belo_modo``: "mcp" (Belo real) o "simulado". El frontend muestra los controles de la demo que
    corresponden: con Belo real, depositar, confirmar y mover a la alcancía se hacen en la app de Belo."""
    return {"estado": "ok", "grafo_conectado": not getattr(deps.obtener_flujo(), "provisional", False),
            "belo_modo": config.belo_modo(), "historial_semilla": config.historial_semilla()}
