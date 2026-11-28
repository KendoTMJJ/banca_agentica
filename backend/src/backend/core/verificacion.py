"""Verificador: cierra lo que quedó esperando a la persona, leyendo Belo (solo lectura).

Después del ejecutor, una operación queda en uno de dos estados de espera:

- ``esperando_confirmacion``: Belo le pidió a la persona que la apruebe (en la app o en el link).
  Se consulta la transacción por su id (``resultado["id_belo"]``):
  ``completada`` → ``ejecutada``; ``fallida`` (rechazada, vencida, sin saldo) → ``fallida``.
- ``esperando_persona``: la persona tiene que mover el dinero a su alcancía (Belo no deja hacerlo
  por API). Se lee el saldo de la alcancía y se compara con ``saldo_antes`` de la instrucción.
  Si varias operaciones esperan la misma alcancía, el aumento se reparte en orden de creación:
  nunca se da por movido dos veces el mismo dinero.

No escribe en Belo ni reintenta nada: solo lee y cambia estados con la máquina de estados.
Quien lo llama (la API) reanuda después los flujos de las operaciones que se cerraron.
"""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from backend.belo import ErrorBeloNoDisponible, ErrorBeloRechazo
from backend.core.bitacora import registrar_evento
from backend.core.ejecucion import con_precio
from backend.core.idempotencia import gestor_idempotencia
from backend.core.maquina_estados import transicionar
from backend.core.modelos import EstadoOperacion, Operacion, TransicionInvalida
from backend.core.operaciones import listar_operaciones, obtener_operacion

ESPERANDO_CONFIRMACION = EstadoOperacion.ESPERANDO_CONFIRMACION
ESPERANDO_PERSONA = EstadoOperacion.ESPERANDO_PERSONA

MOTIVOS_FALLA = {
    "rechazada": "La rechazaste en Belo: no se movió dinero.",
    "vencida": "Venció sin que la confirmaras en Belo: no se movió dinero.",
}


@dataclass
class ResultadoVerificacion:
    cerradas: list[Operacion] = field(default_factory=list)   # pasaron a ejecutada o fallida
    pendientes: int = 0                                         # siguen esperando
    belo_respondio: bool = True


def _decimal(valor) -> Decimal | None:
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return numero if numero.is_finite() else None


def _cerrar(op: Operacion, hacia: EstadoOperacion, mensaje: str, resultado: dict,
            referencia: str | None = None) -> Operacion | None:
    """Cambia el estado y la reserva de idempotencia. None si otra verificación ganó."""
    try:
        cerrada = transicionar(op.id, op.estado, hacia, mensaje=mensaje, resultado=resultado)
    except TransicionInvalida:
        return None
    if hacia == EstadoOperacion.EJECUTADA:
        gestor_idempotencia.marcar_completada(op.clave_idempotencia, referencia, resultado)
    else:
        gestor_idempotencia.marcar_fallida(op.clave_idempotencia, str(resultado.get("error") or "fallida"))
    return cerrada


# ---------------------------------------------------------------- confirmaciones en Belo


def verificar_confirmacion(op: Operacion, belo) -> Operacion | None:
    """Una operación ``esperando_confirmacion``. Devuelve la operación cerrada o None si sigue igual.

    Lanza ``ErrorBeloNoDisponible`` si Belo no responde (se reintenta en el próximo chequeo).
    """
    id_belo = (op.resultado or {}).get("id_belo")
    if not id_belo:
        registrar_evento(op.id, "verificacion", "No tiene el id de Belo para verificarla")
        return None
    try:
        tx = belo.obtener_transaccion(str(id_belo))
    except ErrorBeloRechazo:
        registrar_evento(op.id, "verificacion", "Belo no encuentra la transacción; se vuelve a consultar más tarde")
        return None
    estado = (tx or {}).get("estado")
    resultado = {**(op.resultado or {}), "transaccion": tx}
    if estado == "completada":
        if tx.get("monto_destino"):
            resultado["monto_recibido"] = str(tx["monto_destino"])
        if tx.get("tipo") == "conversion":
            # La tasa final es la de la transacción completada (Belo real puede no devolver precio al cotizar).
            resultado["cotizacion"] = con_precio({**(resultado.get("cotizacion") or {}),
                                                  **{k: tx[k] for k in ("monto", "monto_destino", "moneda_destino", "precio")
                                                     if tx.get(k) not in (None, "")}})
        return _cerrar(op, EstadoOperacion.EJECUTADA, "Confirmada en Belo y completada", resultado, str(id_belo))
    if estado == "fallida":
        motivo = tx.get("motivo") or tx.get("aprobacion") or "fallida_en_belo"
        resultado["error"] = motivo
        texto = MOTIVOS_FALLA.get(motivo, "Belo no la completó; no se movió dinero.")
        if motivo == "saldo_insuficiente":
            texto = "La confirmaste, pero no alcanzó el saldo: no se movió dinero."
        return _cerrar(op, EstadoOperacion.FALLIDA, texto, resultado)
    return None   # esperando_aprobacion, procesando, cotizada: todavía no


# ---------------------------------------------------------------- alcancías


def verificar_alcancias(ops: list[Operacion], belo) -> list[Operacion]:
    """Operaciones ``esperando_persona``: ¿ya llegó el dinero a la alcancía?

    Por alcancía, en orden de creación: el aumento sobre el ``saldo_antes`` más viejo se va
    asignando a cada operación mientras alcance.
    """
    if not ops:
        return []
    saldos = {str(a.get("id")): _decimal(a.get("saldo")) for a in belo.obtener_alcancias()}
    por_alcancia: dict[str, list[tuple[Operacion, dict]]] = {}
    for op in ops:
        instruccion = (op.resultado or {}).get("instruccion") or {}
        por_alcancia.setdefault(str(instruccion.get("alcancia_id") or op.destino), []).append((op, instruccion))

    cerradas: list[Operacion] = []
    for alcancia, grupo in por_alcancia.items():
        saldo = saldos.get(alcancia)
        if saldo is None:
            continue
        grupo.sort(key=lambda par: par[0].creado_en)
        base = _decimal(grupo[0][1].get("saldo_antes"))
        if base is None:
            continue
        disponible = saldo - base
        for op, instruccion in grupo:
            monto = _decimal(instruccion.get("monto")) or op.monto
            if disponible < monto:
                break   # las siguientes son más nuevas: esperan a esta
            disponible -= monto
            resultado = {**(op.resultado or {}), "saldo_verificado": str(saldo)}
            cerrada = _cerrar(op, EstadoOperacion.EJECUTADA,
                              f"Lo moviste a tu alcancía (saldo actual {saldo})", resultado, f"alcancia:{alcancia}")
            if cerrada:
                cerradas.append(cerrada)
    return cerradas


# ---------------------------------------------------------------- todo junto


def verificar_pendientes(belo) -> ResultadoVerificacion:
    """Revisa todo lo que espera a la persona. Si Belo no responde, lo deja para el próximo chequeo."""
    resultado = ResultadoVerificacion()
    for op in listar_operaciones(estado=ESPERANDO_CONFIRMACION, limite=10_000):
        try:
            cerrada = verificar_confirmacion(op, belo)
        except (ErrorBeloNoDisponible, OSError):
            resultado.belo_respondio = False
            break
        if cerrada:
            resultado.cerradas.append(cerrada)
    if resultado.belo_respondio:
        try:
            resultado.cerradas.extend(
                verificar_alcancias(listar_operaciones(estado=ESPERANDO_PERSONA, limite=10_000), belo))
        except (ErrorBeloNoDisponible, OSError):
            resultado.belo_respondio = False
    resultado.pendientes = sum(
        len(listar_operaciones(estado=e, limite=10_000)) for e in (ESPERANDO_CONFIRMACION, ESPERANDO_PERSONA))
    return resultado


def verificar_una(op_id: str, belo) -> Operacion:
    """Verifica una sola operación (para el botón de la demo). Devuelve su estado actual."""
    op = obtener_operacion(op_id)
    if op.estado == ESPERANDO_CONFIRMACION:
        verificar_confirmacion(op, belo)
    elif op.estado == ESPERANDO_PERSONA:
        verificar_alcancias(listar_operaciones(estado=ESPERANDO_PERSONA, limite=10_000), belo)
    return obtener_operacion(op_id)
