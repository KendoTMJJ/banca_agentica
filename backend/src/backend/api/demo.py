"""Disparadores de la demo. Solo la API los usa (la prueba de arquitectura se lo prohíbe a los agentes)."""

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.api.dependencias import BeloDep, FlujoDep
from backend.api.flujo_ingreso import RespuestaIngreso, iniciar_flujo_de_ingreso
from backend.api.ingresos import monedas_de_ingreso, revisar_ingresos
from backend.api.verificacion import verificar_y_reanudar
from backend.core.db import reiniciar_bd
from backend.core.ingresos import obtener_ingreso, obtener_ingreso_por_referencia
from backend.core.modelos import (
    Moneda,
    Reglas,
    reglas_ingresos_de_la_demo,
    validar_monto,
)
from backend.core.reglas import guardar_reglas

router = APIRouter(prefix="/demo", tags=["demo"])


class IngresoDemo(BaseModel):
    # Quien envía: dato externo, nunca se interpreta. Vacío = como Belo real, que no dice quién pagó.
    cliente: str = Field(default="", max_length=100)
    monto: Decimal
    moneda: Moneda = Moneda.USD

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


@router.post("/ingreso", response_model=RespuestaIngreso)
def llega_un_ingreso(cuerpo: IngresoDemo, belo: BeloDep, flujo: FlujoDep):
    """Llega un depósito al simulador y se detecta igual que con Belo real (misma revisión).

    No es idempotente (cada llamada es un depósito nuevo): no reintentes esta llamada si el flujo
    falló; usa /procesar. Con Belo real no existe: el depósito lo hace una persona de verdad.
    """
    if not hasattr(belo, "simular_deposito"):
        raise HTTPException(status_code=501, detail="Con Belo real el ingreso llega como depósito: "
                                                    "deposita en la cuenta y usa POST /ingresos/revisar")
    if cuerpo.moneda.value not in monedas_de_ingreso():
        raise HTTPException(status_code=400, detail="Esa moneda no cuenta como cobro: revisa BELO_MONEDAS_INGRESO en backend/.env")
    try:
        id_deposito = belo.simular_deposito(str(cuerpo.monto), cuerpo.moneda.value, cuerpo.cliente)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    resultado = revisar_ingresos(belo, flujo)
    ingreso = obtener_ingreso_por_referencia(id_deposito)
    if ingreso is None:
        raise HTTPException(status_code=500, detail="El depósito no se pudo registrar como ingreso")
    respuesta = next((r for r in resultado.nuevos if r.ingreso_id == ingreso.id), None)
    # Si no está entre los nuevos, lo detectó otra revisión al mismo tiempo (el vigía): se informa igual.
    return respuesta or RespuestaIngreso(ingreso_id=ingreso.id, thread_id=f"ingreso_{ingreso.id}",
                                         flujo_provisional=getattr(flujo, "provisional", False))


@router.post("/ingreso/{ingreso_id}/procesar", response_model=RespuestaIngreso)
def procesar_ingreso(ingreso_id: str, flujo: FlujoDep):
    """Vuelve a correr el flujo de un ingreso ya registrado. Seguro de repetir: las propuestas usan la
    clave <tipo>_<ingreso_id>, así que no se duplican impuestos, ahorro ni conversión."""
    ingreso = obtener_ingreso(ingreso_id)
    if ingreso is None:
        raise HTTPException(status_code=404, detail=f"No existe el ingreso {ingreso_id}")
    return iniciar_flujo_de_ingreso(flujo, ingreso)


@router.post("/reiniciar")
def reiniciar(belo: BeloDep, flujo: FlujoDep):
    """Vuelve al estado inicial de NUESTRO sistema: base vacía (reglas por defecto) y sin flujos.

    Con Belo real los saldos no se tocan (son de verdad). Con el simulador, vuelven a la semilla.
    """
    saldos_reiniciados = hasattr(belo, "reiniciar_demo")
    if saldos_reiniciados:
        belo.reiniciar_demo()
    reiniciar_bd()
    if saldos_reiniciados:
        # El simulador trae alcancías "Impuestos" y "Ahorro": la demo arranca con esos apartados.
        guardar_reglas(Reglas(ingresos=reglas_ingresos_de_la_demo()))
    return {"ok": True, "flujos_borrados": flujo.reiniciar(), "saldos_reiniciados": saldos_reiniciados}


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


class AprobacionEnBelo(BaseModel):
    aprobar: bool = True


@router.post("/belo/aprobar/{id_transaccion}")
def aprobar_en_belo(id_transaccion: str, cuerpo: AprobacionEnBelo, belo: BeloDep, flujo: FlujoDep):
    """Lo que en la realidad hace la persona en la app de Belo: aprobar o rechazar una operación.
    Después verifica enseguida (sin esperar al vigía) para que el flujo siga en la demo."""
    if not hasattr(belo, "simular_aprobacion"):
        raise HTTPException(status_code=501, detail="Con Belo real se aprueba en la app de Belo")
    try:
        transaccion = belo.simular_aprobacion(id_transaccion, aprobar=cuerpo.aprobar)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    verificar_y_reanudar(belo, flujo)
    return transaccion


class DepositoEnAlcancia(BaseModel):
    alcancia_id: str = Field(min_length=1, max_length=50)
    monto: Decimal

    @field_validator("monto")
    @classmethod
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        return validar_monto(valor)


@router.post("/belo/alcancia")
def mover_a_alcancia(cuerpo: DepositoEnAlcancia, belo: BeloDep, flujo: FlujoDep):
    """Lo que en la realidad hace la persona en la app: mover dinero a una alcancía. Verifica enseguida."""
    if not hasattr(belo, "simular_deposito_en_alcancia"):
        raise HTTPException(status_code=501, detail="Con Belo real se mueve a la alcancía desde la app de Belo")
    try:
        alcancia = belo.simular_deposito_en_alcancia(cuerpo.alcancia_id, str(cuerpo.monto))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    verificar_y_reanudar(belo, flujo)
    return alcancia
