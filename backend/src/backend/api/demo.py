"""Disparadores de la demo. Solo la API los usa (la prueba de arquitectura se lo prohíbe a los agentes)."""

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.api.dependencias import BeloDep, Flujo, FlujoDep, log
from backend.core.bitacora import registrar_evento
from backend.core.db import reiniciar_bd
from backend.core.ingresos import obtener_ingreso, registrar_ingreso
from backend.core.modelos import Ingreso, Moneda, validar_monto

router = APIRouter(prefix="/demo", tags=["demo"])


class IngresoDemo(BaseModel):
    cliente: str = Field(min_length=1, max_length=100)
    monto: Decimal
    moneda: Moneda = Moneda.USD
    descripcion: str = Field(default="", max_length=300)   # dato externo: se guarda, nunca se interpreta

    @field_validator("monto", mode="before")
    @classmethod
    def _sin_float(cls, valor):
        if isinstance(valor, float):
            raise ValueError("El monto debe enviarse como texto (por ejemplo, \"1000.00\"), nunca como número decimal")  # noqa: TRY004
        return valor

    @field_validator("monto")
    @classmethod
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        return validar_monto(valor)


class RespuestaIngreso(BaseModel):
    ingreso_id: str
    thread_id: str | None     # None si el flujo falló: el ingreso ya quedó registrado y se reintenta con /procesar
    flujo_provisional: bool   # True mientras el grafo de agentes no esté conectado
    aviso: str | None = None


def _iniciar_flujo(flujo: Flujo, ingreso: Ingreso) -> RespuestaIngreso:
    """El dinero ya entró: si el flujo falla, se registra y se responde igual, para que nadie
    reintente la acreditación (eso sí duplicaría el ingreso)."""
    evento = {
        "tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente,
        "monto": str(ingreso.monto), "moneda": ingreso.moneda.value, "descripcion": ingreso.descripcion,
    }
    provisional = getattr(flujo, "provisional", False)
    try:
        thread_id = flujo.iniciar(evento)
    except Exception as error:  # noqa: BLE001 - el ingreso ya está registrado; el flujo se reintenta aparte
        log.exception("No se pudo iniciar el flujo del ingreso %s", ingreso.id)
        registrar_evento(ingreso.id, "error", f"No se pudo iniciar el flujo del ingreso: {type(error).__name__}")
        return RespuestaIngreso(ingreso_id=ingreso.id, thread_id=None, flujo_provisional=provisional,
                                aviso=f"El ingreso quedó registrado, pero el flujo falló. "
                                      f"Reintenta con POST /demo/ingreso/{ingreso.id}/procesar")
    return RespuestaIngreso(ingreso_id=ingreso.id, thread_id=thread_id, flujo_provisional=provisional)


@router.post("/ingreso", response_model=RespuestaIngreso)
def llega_un_ingreso(cuerpo: IngresoDemo, belo: BeloDep, flujo: FlujoDep):
    """Llega un pago de un cliente: Belo lo acredita, el núcleo lo registra y arranca el flujo de agentes.

    No es idempotente (cada llamada es un pago nuevo): no reintentes esta llamada si el flujo falló.
    """
    try:
        belo.simular_ingreso(cuerpo.cliente, str(cuerpo.monto), cuerpo.moneda.value, cuerpo.descripcion)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    ingreso = registrar_ingreso(cuerpo.monto, cuerpo.moneda, cuerpo.cliente, cuerpo.descripcion)
    return _iniciar_flujo(flujo, ingreso)


@router.post("/ingreso/{ingreso_id}/procesar", response_model=RespuestaIngreso)
def procesar_ingreso(ingreso_id: str, flujo: FlujoDep):
    """Vuelve a correr el flujo de un ingreso ya registrado. Seguro de repetir: las propuestas usan la
    clave <tipo>_<ingreso_id>, así que no se duplican impuestos, ahorro ni conversión."""
    ingreso = obtener_ingreso(ingreso_id)
    if ingreso is None:
        raise HTTPException(status_code=404, detail=f"No existe el ingreso {ingreso_id}")
    return _iniciar_flujo(flujo, ingreso)


@router.post("/reiniciar")
def reiniciar(belo: BeloDep, flujo: FlujoDep):
    """Vuelve al estado inicial: saldos de la semilla, base vacía (reglas por defecto) y sin flujos."""
    belo.reiniciar_demo()
    reiniciar_bd()
    return {"ok": True, "flujos_borrados": flujo.reiniciar()}


class CobroTarjetaDemo(BaseModel):
    comercio: str = Field(min_length=1, max_length=100)
    monto: Decimal
    moneda: Moneda = Moneda.USD
    descripcion: str = Field(default="", max_length=300)


@router.post("/cobro-tarjeta")
def cobro_de_tarjeta(cuerpo: CobroTarjetaDemo, belo: BeloDep):
    """Disparador del agente de riesgo. Disponible cuando el simulador tenga simular_cobro_tarjeta."""
    if not hasattr(belo, "simular_cobro_tarjeta"):
        raise HTTPException(status_code=501, detail="El simulador todavía no permite simular cobros de tarjeta")
    belo.simular_cobro_tarjeta(cuerpo.comercio, str(cuerpo.monto), cuerpo.moneda.value, cuerpo.descripcion)
    return {"ok": True}


class FallaDemo(BaseModel):
    modo: Literal["caida_antes", "timeout_despues"] | None


@router.post("/fallas")
def configurar_fallas(cuerpo: FallaDemo, belo: BeloDep):
    """La próxima escritura en Belo falla una vez: "caida_antes" (no procesa) o "timeout_despues"
    (procesa pero la respuesta se pierde → la operación queda 'desconocida' y se reconcilia)."""
    if not hasattr(belo, "configurar_fallas"):
        raise HTTPException(status_code=501, detail="El cliente de Belo no permite simular fallas")
    belo.configurar_fallas(cuerpo.modo)
    return {"ok": True, "modo": cuerpo.modo}
