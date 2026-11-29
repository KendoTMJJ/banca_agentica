"""API de la banca agéntica.

Correr (desde backend/):  uv run backend      (host, puerto y recarga salen de backend/.env)
Documentación interactiva: http://<API_HOST>:<API_PUERTO>/docs
"""

import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend import (
    config,  # primero: carga backend/.env antes que cualquier otro módulo
    contexto,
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
from backend.belo import cerrar_clientes
from backend.core.db import inicializar_bd
from backend.core.reconciliacion import recuperar_al_arrancar
from backend.sesiones import api as sesiones
from backend.sesiones import servicio as servicio_sesiones

SEGUNDOS_ENTRE_PURGAS = 3600


def _recuperar_todos() -> None:
    """Ordena lo que quedó a medias si el servidor se cortó, persona por persona (nunca reintenta a ciegas)."""
    for usuario in deps.usuarios_para_vigias():
        with contexto.como_usuario(usuario):
            try:
                recuperar_al_arrancar(deps.obtener_cliente_belo())
            except Exception:  # noqa: BLE001 - sin Belo igual se puede consultar; se reintenta al reconciliar
                deps.log.exception("No se pudo completar la recuperación al arrancar")


def _purgar_cada_hora(parar: threading.Event) -> None:
    """Las sesiones sin uso durante el período de renovación vencen (el ``purgeExpiredSessions`` de NestJS)."""
    while True:
        try:
            servicio_sesiones.purgar()
        except Exception:  # noqa: BLE001 - se reintenta en la próxima vuelta
            deps.log.exception("No se pudieron purgar las sesiones vencidas")
        if parar.wait(SEGUNDOS_ENTRE_PURGAS):
            return


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    if config.auth_modo() == "demo":
        inicializar_bd()        # el usuario único; con login, la base de cada persona se crea a su primer uso
    elif config.api_host() not in ("127.0.0.1", "localhost"):
        deps.log.info("API expuesta en %s: cada petición exige una sesión (AUTH_MODO=belo)", config.api_host())
    _recuperar_todos()
    parar_purga = threading.Event()
    if config.auth_modo() == "belo":
        threading.Thread(target=_purgar_cada_hora, args=(parar_purga,), name="purga-sesiones", daemon=True).start()
    # Un vigía revisa los depósitos de cada persona cada N segundos (BELO_REVISAR_INGRESOS_SEGUNDOS; 0 = apagado).
    vigia = None
    segundos = config.belo_revisar_ingresos_segundos()
    if segundos > 0:
        vigia = ingresos.Vigia(deps.obtener_cliente_belo, deps.obtener_flujo, segundos)
        vigia.iniciar()
    # Otro vigía cierra lo que espera a la persona en Belo y reanuda los flujos (BELO_VERIFICAR_SEGUNDOS).
    verificador = None
    if config.belo_verificar_segundos() > 0:
        verificador = verificacion.Vigia(deps.obtener_cliente_belo, deps.obtener_flujo,
                                         config.belo_verificar_segundos())
        verificador.iniciar()
    yield
    parar_purga.set()
    for hilo in (vigia, verificador):
        if hilo is not None:
            hilo.detener()
    cerrar_clientes()   # la sesión MCP de cada persona cierra en orden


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
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)
registrar_manejadores(app)
# Todo lo que lee o mueve el dinero de una persona exige su sesión (y corre en SU carpeta de datos).
PROTEGIDO = [Depends(sesiones.autorizar)]
for modulo in (operaciones, consultas, flujos, explicaciones, ingresos, demo, facturas, verificacion,
               inteligencia, conciliacion):
    app.include_router(modulo.router, dependencies=PROTEGIDO)
app.include_router(sesiones.router)


@app.get("/salud", tags=["sistema"])
def salud():
    """Pública. ``belo_modo``: "mcp" (Belo real) o "simulado"; ``auth_modo``: "belo" (el frontend pide
    iniciar sesión con Belo) o "demo" (sin login). Con ``belo_auth_url`` y ``belo_recurso`` el frontend
    arma el login sin tener esos datos repetidos en su configuración."""
    return {"estado": "ok", "grafo_conectado": not getattr(deps.obtener_flujo(), "provisional", False),
            "belo_modo": config.belo_modo(), "historial_semilla": config.historial_semilla(),
            "auth_modo": config.auth_modo(), "belo_auth_url": config.belo_auth_url(),
            "belo_recurso": config.belo_recurso()}
