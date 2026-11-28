"""API de la banca agéntica.

Correr (desde backend/):  uv run uvicorn backend.app:app --reload --app-dir src
Documentación interactiva: http://127.0.0.1:8000/docs
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

# Antes de importar los agentes: leen MODELO_LLM, LLM_TIMEOUT… del entorno. No pisa lo ya exportado.
# Las pruebas lo apagan (tests/conftest.py) para no usar claves reales.
if os.getenv("BANCA_CARGAR_ENV", "true").lower() != "false":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import consultas, demo, flujos, operaciones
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
    yield


app = FastAPI(
    title="Banca agéntica",
    description="Agente financiero con mandato: la IA decide el plan, el motor garantiza los límites, "
                "la persona aprueba lo que se sale de ellos.",
    version="0.1.0",
    lifespan=ciclo_de_vida,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["*"],
)
registrar_manejadores(app)
app.include_router(operaciones.router)
app.include_router(consultas.router)
app.include_router(flujos.router)
app.include_router(demo.router)


@app.get("/salud", tags=["sistema"])
def salud():
    return {"estado": "ok", "grafo_conectado": not getattr(deps.obtener_flujo(), "provisional", False)}
