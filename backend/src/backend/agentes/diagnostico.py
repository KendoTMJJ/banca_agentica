"""Diagnóstico de operaciones que no se completaron: qué pasó, por qué y qué se puede hacer.

La clasificación es determinista (el código de error de Belo y el estado verificado). La IA solo
puede reescribir la explicación con más calidez; nunca decide reintentar nada. Las opciones que se
ofrecen son las que el sistema ya permite de forma segura (reconciliar, re-proponer en el próximo
flujo, revisar el mandato) y se muestran como información, no se ejecutan solas.
"""

from typing import Literal

from pydantic import BaseModel

from backend.core.bitacora import listar_eventos
from backend.core.modelos import EstadoOperacion, Operacion, TipoOperacion

Categoria = Literal[
    "rechazada_por_ti", "vencida", "sin_saldo", "cotizacion_distinta", "cotizacion_vencida",
    "datos_invalidos", "belo_no_respondio", "por_verificar", "bloqueada_por_mandato", "otra",
]

CATALOGO: dict[str, tuple[Categoria, str, list[str]]] = {
    # código → (categoría, qué pasó, opciones seguras)
    "rechazada": ("rechazada_por_ti", "La rechazaste en la app de Belo, así que no se movió dinero.",
                  ["Si fue sin querer, el agente la vuelve a proponer en el próximo flujo."]),
    "vencida": ("vencida", "Belo da 15 minutos para confirmar y pasaron sin que la confirmaras. No se movió dinero.",
                ["El agente la vuelve a proponer en el próximo flujo, con una cotización nueva."]),
    "saldo_insuficiente": ("sin_saldo", "La confirmaste, pero en ese momento no alcanzaba el saldo. No se movió dinero.",
                           ["Cuando entre un cobro, el agente la vuelve a proponer.",
                            "Puedes revisar el orden de prioridad de tus gastos fijos en tus reglas."]),
    "cotizacion_distinta_a_lo_aprobado": (
        "cotizacion_distinta", "Belo cotizó un monto distinto al aprobado y el agente no confirmó. No se movió dinero.",
        ["El agente la vuelve a proponer con una cotización nueva.",
         "Si vuelve a pasar, conviene revisar el monto en tus reglas."]),
    "cotizacion_vencida": ("cotizacion_vencida", "La cotización venció antes de confirmar. No se movió dinero.",
                           ["El agente la vuelve a proponer con una cotización nueva."]),
    "parametro_invalido": ("datos_invalidos", ("Belo no aceptó los datos de la operación (por ejemplo, el destino). "
                           "No se movió dinero."), ["Revisa el destino de ese gasto fijo en tus reglas."]),
    "cotizacion_sin_id": ("datos_invalidos", ("Belo devolvió una cotización incompleta y el agente no siguió. "
                          "No se movió dinero."), ["El agente la vuelve a proponer en el próximo flujo."]),
}


class Diagnostico(BaseModel):
    operacion_id: str
    estado: EstadoOperacion
    categoria: Categoria
    que_paso: str
    se_movio_dinero: Literal["no", "si", "verificando"]
    opciones: list[str]
    codigo: str | None = None          # el código técnico, para soporte


def diagnosticar(op: Operacion) -> Diagnostico | None:
    """None si la operación no tuvo un problema (está en curso o salió bien)."""
    resultado = op.resultado or {}
    codigo = str(resultado.get("error") or "") or None

    if op.estado == EstadoOperacion.DESCONOCIDA:
        return Diagnostico(
            operacion_id=op.id, estado=op.estado, categoria="por_verificar", se_movio_dinero="verificando",
            que_paso="Belo no respondió justo al confirmar: no sabemos todavía si la recibió. No se reintenta a "
                     "ciegas; se le pregunta a Belo por esa misma transacción.",
            opciones=["Se verifica sola cada pocos segundos.", "Puedes pedir la verificación ahora (reconciliar)."],
            codigo=codigo)
    if op.estado == EstadoOperacion.BLOQUEADA:
        return Diagnostico(
            operacion_id=op.id, estado=op.estado, categoria="bloqueada_por_mandato", se_movio_dinero="no",
            que_paso=f"Tus reglas no lo permiten ({op.regla_aplicada}). El motor de reglas la frenó antes de Belo.",
            opciones=["Si quieres permitirlo, cambia esa regla en Reglas de BIA."], codigo=op.regla_aplicada)
    if op.estado != EstadoOperacion.FALLIDA:
        return None

    if codigo in CATALOGO:
        categoria, texto, opciones = CATALOGO[codigo]
    elif any("no respondió" in e.mensaje or "interrump" in e.mensaje for e in listar_eventos(operacion_id=op.id)):
        categoria, texto, opciones = ("belo_no_respondio", "Se cortó antes de llegar a Belo. No se movió dinero.",
                                      ["El agente la vuelve a proponer en el próximo flujo."])
    else:
        categoria, texto, opciones = ("otra", "Belo no la completó. No se movió dinero.",
                                      ["El agente la vuelve a proponer en el próximo flujo."])
    return Diagnostico(operacion_id=op.id, estado=op.estado, categoria=categoria, que_paso=texto,
                       se_movio_dinero="no", opciones=_opciones_reales(op, opciones), codigo=codigo)


def _opciones_reales(op: Operacion, opciones: list[str]) -> list[str]:
    """Solo los pagos se vuelven a proponer solos en el próximo flujo. Lo que sale de un cobro
    (conversión, impuestos, ahorro) se hace una vez por cobro: no prometer lo que no pasa."""
    if op.tipo == TipoOperacion.PAGO:
        return opciones
    return [o for o in opciones if "vuelve a proponer" not in o] + [
        "Como es parte del reparto de ese cobro, no se repite sola: el próximo cobro trae su propio reparto."]
