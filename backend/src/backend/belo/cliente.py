"""La interfaz de Belo que usa el sistema: la del MCP real (https://b2b.belo.app/mcp), en nuestro vocabulario.

Dos implementaciones con exactamente esta forma:
- ``ClienteBeloMCP`` (belo/mcp.py): Belo real.
- ``ClienteBeloSimulado`` (belo/simulado.py): para las pruebas y para desarrollar sin saldo real.
  Puede lo mismo que Belo real y nada más; lo que en la realidad hace la persona en la app de Belo
  (depositar, aprobar una operación, mover dinero a una alcancía) tiene un disparador ``simular_*``.

Lo que Belo real NO permite (y por eso no está): mover dinero a una alcancía (lo hace la persona),
congelar una tarjeta, ejecutar algo sin la aprobación de la persona en Belo.

Formas (todos los montos son texto decimal; monedas en nuestro código: USD, USDC, ARS, BRL…):

- Saldo:        {"cuenta": "cuenta_usd", "moneda": "USD", "disponible": "150.00"}
- Alcancía:     {"id", "nombre", "moneda", "saldo", "rendimiento"}
- Transacción:  {"id", "tipo", "estado", "aprobacion", "moneda", "monto", "fecha", "entrante",
                 "contraparte", ...detalles del tipo}
    tipo:       deposito | conversion | transferencia | pago_pix | retiro
    estado:     cotizada | esperando_aprobacion | procesando | completada | fallida
    aprobacion: None | esperando | aprobada | rechazada | vencida

Escrituras, siempre en dos pasos y solo desde el ejecutor (lo vigila test_arquitectura):
1. ``cotizar_conversion`` / ``cotizar_transferencia``: no mueve nada; devuelve la transacción
   ``cotizada`` con su ``id`` (que funciona como clave de idempotencia) y su vencimiento.
2. ``confirmar_operacion(id, tipo)``: Belo le pide a la persona que la apruebe. Devuelve la
   transacción ``esperando_aprobacion`` (con ``link`` si hay que aprobar en una página de Belo).
Después, ``obtener_transaccion(id)`` dice cómo terminó: ``completada`` o ``fallida`` (rechazada o
vencida: no se movió nada).
"""

from typing import Protocol


class ErrorBeloNoDisponible(Exception):
    """Timeout o caída: NO significa que la operación falló (CONTRATOS §6). Nunca reintentar a ciegas."""


class ErrorBeloRechazo(Exception):
    """Belo respondió que no (parámetro inválido, saldo insuficiente, cotización vencida…).
    Es una respuesta definitiva: no se movió dinero."""


TIPOS_DE_TRANSACCION = ("deposito", "conversion", "transferencia", "pago_pix", "retiro")
ESTADOS_DE_TRANSACCION = ("cotizada", "esperando_aprobacion", "procesando", "completada", "fallida")
TIPOS_DE_DESTINO = ("ALIAS", "CBU", "CVU", "BELOTAG", "EMAIL")   # transferencias que usamos


class ClienteBelo(Protocol):
    # ---------------------------------------------------------------- lecturas
    def obtener_saldos(self) -> list[dict]: ...
    def obtener_rendimientos(self) -> dict[str, str]: ...
    def obtener_cotizacion(self, de: str, a: str) -> dict: ...
    def obtener_alcancias(self, moneda: str | None = None) -> list[dict]: ...
    def obtener_movimientos(self, desde: str | None = None, tipo: str | None = None,
                            limite: int = 50) -> list[dict]: ...
    def obtener_transaccion(self, id_transaccion: str) -> dict: ...
    def consultar_operacion(self, clave: str) -> dict: ...
    # ---------------------------------------------------------------- escrituras (solo el ejecutor)
    def cotizar_conversion(self, de: str, a: str, monto: str) -> dict: ...
    def cotizar_transferencia(self, destino: str, tipo_destino: str, monto: str, moneda: str) -> dict: ...
    def confirmar_operacion(self, id_transaccion: str, tipo: str) -> dict: ...


def consulta_para_reconciliar(transaccion: dict | None) -> dict:
    """Traduce una transacción a lo que espera core.reconciliacion.

    completada → se ejecutó; fallida → no se movió nada (encontrada=False); lo demás no es
    concluyente y la operación sigue por verificar.
    """
    if not transaccion:
        return {"encontrada": False}
    estado = transaccion.get("estado")
    if estado == "completada":
        return {"encontrada": True, "estado": "completada",
                "resultado": {"referencia_externa": transaccion.get("id"), **{
                    k: transaccion[k] for k in ("monto", "moneda", "monto_destino", "moneda_destino", "precio")
                    if transaccion.get(k) is not None}}}
    if estado == "fallida":
        return {"encontrada": False, "estado": "fallida", "motivo": transaccion.get("aprobacion")}
    return {"encontrada": True, "estado": estado or "desconocido"}
