"""Conciliación de cobros: la persona dice de qué cliente es cada depósito de Belo.

Belo no informa quién envía un depósito. El conciliador sugiere el cliente al detectarlo; aquí la
persona ve los cobros sin nombre, con la sugerencia y su porqué, y confirma o elige otro cliente.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.agentes.conciliador import sugerir_y_guardar
from backend.api.dependencias import BeloDep, log
from backend.core import conciliaciones
from backend.core.historial import nombre_seguro, obtener_historial, panorama_del_mes
from backend.core.ingresos import SIN_NOMBRE, obtener_ingreso
from backend.core.modelos import Ingreso
from backend.core.reglas import obtener_reglas

router = APIRouter(prefix="/conciliacion", tags=["conciliacion"])


class SugerenciaVista(BaseModel):
    cliente: str | None
    confianza: str | None
    motivo: str


class CobroPorConciliar(BaseModel):
    ingreso: Ingreso
    sugerencia: SugerenciaVista | None


class Pendientes(BaseModel):
    cobros: list[CobroPorConciliar]
    clientes_conocidos: list[str]   # para elegir otro cliente sin escribirlo


class Confirmacion(BaseModel):
    cliente: str = Field(min_length=2, max_length=60)

    @field_validator("cliente")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        limpio = nombre_seguro(valor)
        if not limpio or len(limpio) < 2 or limpio == SIN_NOMBRE:
            raise ValueError("Escribe el nombre del cliente (letras, números, espacios, . & -)")
        return limpio


def _clientes_conocidos(belo) -> list[str]:
    try:
        movimientos = obtener_historial(belo).movimientos
    except Exception:  # noqa: BLE001 — sin historial, la persona escribe el nombre
        return []
    return sorted({c["cliente"] for c in panorama_del_mes(movimientos, obtener_reglas())["clientes"]})


@router.get("/pendientes", response_model=Pendientes)
def ver_pendientes(belo: BeloDep):
    """Los cobros de Belo sin nombre, con la sugerencia del agente (la calcula si todavía no la hay)."""
    cobros = []
    for ingreso_id in conciliaciones.pendientes():
        ingreso = obtener_ingreso(ingreso_id)
        if ingreso is None:
            continue
        guardada = conciliaciones.obtener(ingreso_id)
        if guardada is None:
            try:
                sugerir_y_guardar(ingreso, belo)
                guardada = conciliaciones.obtener(ingreso_id)
            except Exception as error:  # noqa: BLE001 — se muestra sin sugerencia
                log.warning("No se pudo sugerir el cliente del ingreso %s (%s)", ingreso_id, type(error).__name__)
        sugerencia = (SugerenciaVista(cliente=guardada.cliente, confianza=guardada.confianza, motivo=guardada.motivo)
                      if guardada else None)
        cobros.append(CobroPorConciliar(ingreso=ingreso, sugerencia=sugerencia))
    return Pendientes(cobros=cobros, clientes_conocidos=_clientes_conocidos(belo))


@router.post("/{ingreso_id}", response_model=Ingreso)
def confirmar(ingreso_id: str, cuerpo: Confirmacion):
    """La persona dice de qué cliente es el cobro. 404 si no existe; 409 si no es un depósito de Belo."""
    ingreso = obtener_ingreso(ingreso_id)
    if ingreso is None:
        raise HTTPException(status_code=404, detail="No existe ese cobro")
    if ingreso.referencia_externa is None:
        raise HTTPException(status_code=409, detail="Ese cobro no vino de Belo: ya tiene su cliente")
    conciliaciones.confirmar(ingreso_id, cuerpo.cliente)
    return obtener_ingreso(ingreso_id)
