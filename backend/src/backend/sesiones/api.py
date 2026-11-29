"""API del módulo de sesiones y la dependencia que autoriza cada petición.

- ``POST   /sesion``          el frontend terminó el login con Belo: abre (o reconecta) la sesión.
- ``POST   /sesion/renovar``  JWT nuevo con el token de renovación (rota el token).
- ``GET    /sesion``          quién soy y mis sesiones.
- ``DELETE /sesion``          cerrar sesión en este dispositivo (``?todas=true``: en todos).

``autorizar`` es el guard: verifica el JWT, mira que la sesión siga vigente y fija el usuario en
``backend.contexto``. Con ``AUTH_MODO=demo`` deja pasar sin token (usuario único, rutas de siempre).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend import config, contexto
from backend.belo.cliente import ErrorBeloNoDisponible
from backend.sesiones import belo_oauth, servicio, tokens

router = APIRouter(prefix="/sesion", tags=["sesion"])

NO_AUTORIZADO = {"WWW-Authenticate": "Bearer"}


class Identidad(BaseModel):
    usuario_id: str | None          # None en modo demo
    sesion_id: str | None
    email: str | None = None


def _bearer(request: Request) -> str | None:
    encabezado = request.headers.get("authorization", "")
    tipo, _, valor = encabezado.partition(" ")
    return valor.strip() if tipo.lower() == "bearer" and valor.strip() else None


async def autorizar(request: Request) -> Identidad:
    """Guard de FastAPI. Async a propósito: fija el usuario en la ``ContextVar`` de la tarea de la
    petición, y los endpoints síncronos (que corren en el threadpool) heredan ese contexto."""
    if config.auth_modo() == "demo":
        return Identidad(usuario_id=None, sesion_id=None)
    token = _bearer(request)
    if token is None:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar", headers=NO_AUTORIZADO)
    try:
        datos = await run_in_threadpool(servicio.autorizar_sesion, token)
    except (tokens.TokenInvalido, servicio.SesionInvalida) as error:
        raise HTTPException(status_code=401, detail="Tu sesión venció o se cerró: vuelve a iniciar sesión",
                            headers=NO_AUTORIZADO) from error
    # Sin reset: la ContextVar vive en la tarea de esta petición y muere con ella.
    contexto.fijar(datos["sub"])
    return Identidad(usuario_id=datos["sub"], sesion_id=datos["sid"], email=datos.get("email"))


IdentidadDep = Annotated[Identidad, Depends(autorizar)]


class InicioSesion(BaseModel):
    """Lo que el frontend obtuvo de Belo al terminar el login (y descarta después de esta llamada)."""

    belo_access_token: str = Field(min_length=20, max_length=8000)
    belo_refresh_token: str = Field(min_length=10, max_length=8000)
    client_id: str = Field(min_length=1, max_length=200)
    dispositivo_id: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    dispositivo: str = Field(default="", max_length=120)


class Renovacion(BaseModel):
    token_renovacion: str = Field(min_length=20, max_length=200)


class SesionEmitida(BaseModel):
    token_acceso: str
    token_renovacion: str
    expira_en: int                  # segundos
    usuario_id: str
    email: str | None


def _emitida(inicio: servicio.Inicio) -> SesionEmitida:
    return SesionEmitida(token_acceso=inicio.token_acceso, token_renovacion=inicio.token_renovacion,
                         expira_en=inicio.expira_en, usuario_id=inicio.usuario_id, email=inicio.email)


def _sin_modo_demo() -> None:
    if config.auth_modo() == "demo":
        raise HTTPException(status_code=409, detail="AUTH_MODO=demo: no hay inicio de sesión")


@router.post("", response_model=SesionEmitida)
def iniciar_sesion(cuerpo: InicioSesion):
    """Abre la sesión de este dispositivo con el login que hizo el frontend con Belo."""
    _sin_modo_demo()
    try:
        return _emitida(servicio.iniciar(cuerpo.belo_access_token, cuerpo.belo_refresh_token, cuerpo.client_id,
                                         cuerpo.dispositivo_id, cuerpo.dispositivo))
    except (belo_oauth.TokenBeloInvalido, servicio.SesionInvalida) as error:
        raise HTTPException(status_code=401, detail="Belo no confirmó tu inicio de sesión: inténtalo de nuevo",
                            headers=NO_AUTORIZADO) from error
    except ErrorBeloNoDisponible as error:
        raise HTTPException(status_code=503, detail="Belo no responde: inténtalo en unos segundos") from error


@router.post("/renovar", response_model=SesionEmitida)
def renovar_sesion(cuerpo: Renovacion):
    _sin_modo_demo()
    try:
        return _emitida(servicio.renovar(cuerpo.token_renovacion))
    except servicio.SesionInvalida as error:
        raise HTTPException(status_code=401, detail="Tu sesión venció o se cerró: vuelve a iniciar sesión",
                            headers=NO_AUTORIZADO) from error


@router.get("")
def ver_sesion(identidad: IdentidadDep):
    """Quién soy y mis sesiones (en modo demo, solo el modo)."""
    if identidad.usuario_id is None:
        return {"auth_modo": "demo", "usuario_id": None, "email": None, "sesiones": []}
    return {"auth_modo": "belo", "usuario_id": identidad.usuario_id, "email": identidad.email,
            "sesion_id": identidad.sesion_id, "sesiones": servicio.sesiones_de(identidad.usuario_id)}


@router.delete("")
def cerrar_sesion(identidad: IdentidadDep, todas: bool = False):
    _sin_modo_demo()
    cerradas = servicio.cerrar(identidad.usuario_id, identidad.sesion_id, todas=todas)
    return {"cerradas": cerradas}
