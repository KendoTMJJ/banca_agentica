"""Ejecutor: lleva a Belo las operaciones aprobadas, una sola vez.

Es el ÚNICO archivo de ``agentes/`` que escribe en Belo, y solo dentro de
``ejecutar_operacion()`` (lo vigila ``tests/test_arquitectura.py``). El núcleo se encarga del
resto: solo actúa si la operación está ``aprobada``, reserva la clave, ejecuta como máximo una
vez, y ante un timeout la deja ``desconocida`` para reconciliar (nunca reintenta a ciegas).

Cada tipo de operación va a su método de Belo, siempre con ``op.clave_idempotencia``:

| Tipo                 | Método de Belo                                          |
|----------------------|---------------------------------------------------------|
| separar_impuestos    | mover_entre_cuentas(origen, destino, monto, moneda, clave) |
| ahorro_rendimiento   | mover_a_rendimiento(monto, moneda, clave)               |
| conversion           | convertir_moneda(de, a, monto, clave)                   |
| pago                 | enviar_pago(destino, monto, moneda, concepto, clave)    |
| congelar_tarjeta     | congelar_tarjeta(id_tarjeta, motivo, clave)             |

Si Belo todavía no tiene el método (el simulador se está completando), la operación NO se toca:
sigue ``aprobada``, queda un aviso y se ejecutará cuando se reanude el flujo con el método listo.
Se verifica ANTES de llamar a ``ejecutar_operacion()``: si no, quedaría ``desconocida`` sin motivo.
"""

from backend.agentes.avisos import registrar_avisos
from backend.core.ejecucion import ejecutar_operacion
from backend.core.modelos import EstadoOperacion, Operacion, TipoOperacion
from backend.core.operaciones import obtener_operacion

PREFIJO_TARJETA = "tarjeta:"

METODOS_BELO = {
    TipoOperacion.SEPARAR_IMPUESTOS: "mover_entre_cuentas",
    TipoOperacion.AHORRO_RENDIMIENTO: "mover_a_rendimiento",
    TipoOperacion.CONVERSION: "convertir_moneda",
    TipoOperacion.PAGO: "enviar_pago",
    TipoOperacion.CONGELAR_TARJETA: "congelar_tarjeta",
}


def argumentos_belo(op: Operacion) -> tuple:
    """Argumentos (posicionales, como en CONTRATOS §4) del método de Belo de cada tipo."""
    monto, moneda, clave = str(op.monto), op.moneda.value, op.clave_idempotencia
    if op.tipo == TipoOperacion.SEPARAR_IMPUESTOS:
        return op.origen, op.destino, monto, moneda, clave
    if op.tipo == TipoOperacion.AHORRO_RENDIMIENTO:
        return monto, moneda, clave
    if op.tipo == TipoOperacion.CONVERSION:
        if op.moneda_destino is None:
            raise ValueError("una conversión necesita moneda_destino")
        return moneda, op.moneda_destino.value, monto, clave
    if op.tipo == TipoOperacion.PAGO:
        return op.destino, monto, moneda, op.motivo, clave
    if op.tipo == TipoOperacion.CONGELAR_TARJETA:
        return op.destino.removeprefix(PREFIJO_TARJETA), op.motivo, clave
    raise ValueError(f"tipo sin método de Belo: {op.tipo}")


def ejecutar_aprobadas(ids_operaciones: list[str], belo) -> list[str]:
    """Ejecuta, en orden, las operaciones ``aprobada`` de la lista. Devuelve los avisos.

    Idempotente: lo ya ejecutado (o en otro estado) se saltea, así que es seguro volver a
    correrlo al reanudar el flujo.
    """
    avisos: list[str] = []
    for op_id in dict.fromkeys(ids_operaciones):
        op = obtener_operacion(op_id)
        if op.estado != EstadoOperacion.APROBADA:
            continue
        nombre = METODOS_BELO.get(op.tipo)
        metodo = getattr(belo, nombre, None) if nombre else None
        try:
            argumentos = argumentos_belo(op)
        except ValueError as error:
            metodo, motivo = None, str(error)
        else:
            motivo = f"Belo todavía no permite '{nombre}'"
        if metodo is None:
            aviso = f"ejecutor: {motivo}: la operación sigue aprobada y se ejecutará al reanudar el flujo."
            registrar_avisos(op_id, [aviso])
            avisos.append(aviso)
            continue
        try:
            final = ejecutar_operacion(op_id, lambda _op, metodo=metodo, argumentos=argumentos: metodo(*argumentos))
        except Exception as error:  # noqa: BLE001 — el núcleo ya la dejó 'desconocida'; el flujo sigue
            aviso = f"ejecutor: error inesperado al ejecutar ({type(error).__name__}); queda por verificar con Belo."
            registrar_avisos(op_id, [aviso])
            avisos.append(aviso)
            continue
        if final.estado == EstadoOperacion.DESCONOCIDA:
            avisos.append(f"ejecutor: Belo no respondió al ejecutar {op_id}; queda por verificar (reconciliación).")
        elif final.estado == EstadoOperacion.FALLIDA:
            avisos.append(f"ejecutor: Belo rechazó {op_id} ({(final.resultado or {}).get('error')}).")
    return avisos
