"""Ejecutor: lleva a Belo las operaciones aprobadas, una sola vez.

Es el ÚNICO archivo de ``agentes/`` que escribe en Belo (lo vigila ``tests/test_arquitectura.py``),
y siempre a través del núcleo: el núcleo verifica que esté ``aprobada``, reserva la clave, guarda
el id de la cotización antes de confirmar y cambia los estados. Este archivo solo dice QUÉ llamar.

Belo real escribe en dos pasos (ver ``belo/cliente.py``): cotizar (no mueve nada) y confirmar
(Belo le pide a la persona que apruebe). Por eso hay dos caminos:

| Tipo                 | Qué hace el ejecutor                                             | Queda en              |
|----------------------|------------------------------------------------------------------|-----------------------|
| conversion           | cotizar_conversion(de, a, monto) → confirmar_operacion(id, "conversion")        | esperando_confirmacion |
| pago                 | cotizar_transferencia(dirección, tipo, monto, moneda) → confirmar(id, "transferencia") | esperando_confirmacion |
| separar_impuestos    | NO llama a Belo (el MCP no mueve plata a alcancías): instrucción para la persona | esperando_persona     |
| ahorro_rendimiento   | Igual que impuestos, hacia la alcancía de ahorro                 | esperando_persona     |

Después, el verificador (P2) lee las transacciones y las alcancías y pasa cada una a
``ejecutada`` o ``fallida``.

Si falta algo para ejecutar (un gasto fijo sin destino, una alcancía que no existe, un tipo que
Belo no permite), la operación NO se toca: sigue ``aprobada``, queda un aviso y se intenta de nuevo
al reanudar el flujo. Se verifica ANTES de entrar al núcleo; si no, quedaría a medio ejecutar.
"""

from decimal import ROUND_UP, Decimal, InvalidOperation

from backend.agentes.avisos import registrar_avisos
from backend.belo import ErrorBeloNoDisponible, ErrorBeloRechazo
from backend.core.ejecucion import ejecutar_en_dos_fases, esperar_a_la_persona
from backend.core.modelos import EstadoOperacion, Operacion, TipoOperacion
from backend.core.operaciones import obtener_operacion
from backend.core.reglas import nombre_comercio, obtener_reglas

TIPOS_CON_COTIZACION = {TipoOperacion.CONVERSION, TipoOperacion.PAGO}
TIPOS_A_ALCANCIA = {TipoOperacion.SEPARAR_IMPUESTOS, TipoOperacion.AHORRO_RENDIMIENTO}
TIPO_EN_BELO = {TipoOperacion.CONVERSION: "conversion", TipoOperacion.PAGO: "transferencia"}


class NoSePuedeEjecutar(Exception):
    """Falta algo para ejecutar. La operación sigue aprobada y se reintenta al reanudar."""


# ---------------------------------------------------------------- preparación (antes del núcleo)


def destino_del_pago(op: Operacion) -> tuple[str, str]:
    """(dirección, tipo) del gasto fijo del mandato al que va el pago."""
    comercio = nombre_comercio(op.destino)
    gasto = obtener_reglas().pagos.gasto_fijo(comercio)
    if gasto is None:
        raise NoSePuedeEjecutar(f"'{comercio}' ya no es un gasto fijo de tus reglas")
    if gasto.destino is None:
        raise NoSePuedeEjecutar(f"el gasto fijo de '{comercio}' no tiene a dónde pagar (falta el destino)")
    return gasto.destino.direccion, gasto.destino.tipo


def buscar_alcancia(op: Operacion, belo) -> dict:
    """La alcancía destino (``op.destino`` es su id en Belo), con su saldo actual. Puede estar en
    otra moneda que la operación (p. ej. impuestos de un cobro en USD a una alcancía en COP)."""
    alcancias = belo.obtener_alcancias()
    alcancia = next((a for a in alcancias if str(a.get("id")) == op.destino), None)
    if alcancia is None:
        raise NoSePuedeEjecutar(f"no encontré la alcancía '{op.destino}' en tu cuenta de Belo")
    return alcancia


SIN_DECIMALES = {"CLP", "COP"}   # en Belo, pesos chilenos y colombianos van sin decimales


def monto_en_moneda(monto: Decimal, de: str, a: str, belo) -> Decimal | None:
    """``monto`` de ``de`` expresado en ``a`` con la cotización de Belo (redondeado hacia arriba:
    nunca se le pide a la persona menos de lo que corresponde). None si no hay cómo cotizarlo:
    Belo cotiza dólar ↔ moneda local, no entre dos monedas locales."""
    dolares = {"USD", "USDC"}
    if de == a or (de in dolares and a in dolares):
        valor = monto
    else:
        try:
            if de in dolares:
                valor = monto * Decimal(str(belo.obtener_cotizacion("USD", a)["tasa"]))
            elif a in dolares:
                valor = monto / Decimal(str(belo.obtener_cotizacion("USD", de)["tasa"]))
            else:
                return None
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return None
    return valor.quantize(Decimal(1) if a in SIN_DECIMALES else Decimal("0.01"), rounding=ROUND_UP)


def _mismo_monto(texto, esperado: Decimal) -> bool:
    try:
        return Decimal(str(texto)) == esperado
    except (InvalidOperation, TypeError, ValueError):
        return False


def _revisar_cotizacion(cotizacion: dict, op: Operacion) -> dict:
    """Lo que cotizó Belo tiene que ser exactamente lo aprobado. Si no, no se confirma."""
    if not isinstance(cotizacion, dict) or not cotizacion.get("id"):
        raise ErrorBeloRechazo("cotizacion_sin_id")
    if cotizacion.get("moneda") != op.moneda.value or not _mismo_monto(cotizacion.get("monto"), op.monto):
        raise ErrorBeloRechazo("cotizacion_distinta_a_lo_aprobado")
    return cotizacion


# ---------------------------------------------------------------- los dos caminos


def _cotizar(op: Operacion, belo, direccion: str | None, tipo_destino: str | None) -> dict:
    """Paso 1: cotizar. No mueve dinero."""
    monto = str(op.monto)
    if op.tipo == TipoOperacion.CONVERSION:
        cotizacion = belo.cotizar_conversion(op.moneda.value, op.moneda_destino.value, monto)
    else:
        cotizacion = belo.cotizar_transferencia(direccion, tipo_destino, monto, op.moneda.value)
    return _revisar_cotizacion(cotizacion, op)


def _confirmar(op: Operacion, belo, cotizacion: dict) -> dict:
    """Paso 2: confirmar. Belo le pide a la persona que apruebe; no espera la respuesta."""
    return belo.confirmar_operacion(cotizacion["id"], TIPO_EN_BELO[op.tipo])


def _ejecutar_con_cotizacion(op: Operacion, belo) -> Operacion:
    direccion = tipo_destino = None
    if op.tipo == TipoOperacion.CONVERSION and op.moneda_destino is None:
        raise NoSePuedeEjecutar("una conversión necesita moneda_destino")
    if op.tipo == TipoOperacion.PAGO:
        direccion, tipo_destino = destino_del_pago(op)
    return ejecutar_en_dos_fases(
        op.id,
        lambda o: _cotizar(o, belo, direccion, tipo_destino),
        lambda o, cotizacion: _confirmar(o, belo, cotizacion),
    )


def instruccion_alcancia(op: Operacion, alcancia: dict, monto_alcancia: Decimal | None = None) -> dict:
    """Lo que la persona tiene que hacer en la app de Belo, y con qué saldo se compara después.

    Si la alcancía es en otra moneda, ``monto_alcancia`` es lo que tiene que mover en ESA moneda
    (el verificador compara contra eso) y el texto dice a cuánto equivale.
    """
    nombre = alcancia.get("nombre") or op.destino
    moneda_alcancia = alcancia.get("moneda") or op.moneda.value
    if monto_alcancia is None or moneda_alcancia == op.moneda.value:
        monto, moneda = op.monto, op.moneda.value
        texto = f"Mové {op.monto} {op.moneda.value} a tu alcancía «{nombre}»."
    else:
        monto, moneda = monto_alcancia, moneda_alcancia
        texto = f"Mové {monto_alcancia} {moneda_alcancia} (≈ {op.monto} {op.moneda.value}) a tu alcancía «{nombre}»."
    instruccion = {
        "accion": "mover_a_alcancia",
        "alcancia_id": op.destino,
        "alcancia_nombre": nombre,
        "monto": str(monto),
        "moneda": moneda,
        "saldo_antes": str(alcancia.get("saldo", "0")),
        "texto": texto,
    }
    if moneda != op.moneda.value:
        instruccion["monto_original"], instruccion["moneda_original"] = str(op.monto), op.moneda.value
    return instruccion


def _ejecutar_a_alcancia(op: Operacion, belo) -> Operacion:
    alcancia = buscar_alcancia(op, belo)   # lectura: si Belo no responde, la op no se toca
    moneda_alcancia = alcancia.get("moneda") or op.moneda.value
    monto_alcancia = None
    if moneda_alcancia != op.moneda.value:
        monto_alcancia = monto_en_moneda(op.monto, op.moneda.value, moneda_alcancia, belo)
        if monto_alcancia is None:
            raise NoSePuedeEjecutar(
                f"la alcancía «{alcancia.get('nombre') or op.destino}» es en {moneda_alcancia} y no tengo cotización "
                f"{op.moneda.value}-{moneda_alcancia}")
    return esperar_a_la_persona(op.id, instruccion_alcancia(op, alcancia, monto_alcancia))


# ---------------------------------------------------------------- nodo


def ejecutar_aprobadas(ids_operaciones: list[str], belo) -> list[str]:
    """Ejecuta, en orden, las operaciones ``aprobada`` de la lista. Devuelve los avisos.

    Idempotente: lo que no está ``aprobada`` (ya en curso, esperando o terminada) se saltea,
    así que es seguro volver a correrlo al reanudar el flujo.
    """
    avisos: list[str] = []

    def avisar(op_id: str, texto: str) -> None:
        aviso = f"ejecutor: {texto}"
        registrar_avisos(op_id, [aviso])
        avisos.append(aviso)

    for op_id in dict.fromkeys(ids_operaciones):
        op = obtener_operacion(op_id)
        if op.estado != EstadoOperacion.APROBADA:
            continue
        try:
            if op.tipo in TIPOS_CON_COTIZACION:
                final = _ejecutar_con_cotizacion(op, belo)
            elif op.tipo in TIPOS_A_ALCANCIA:
                final = _ejecutar_a_alcancia(op, belo)
            else:
                raise NoSePuedeEjecutar(f"Belo no permite '{op.tipo.value}' por API")
        except NoSePuedeEjecutar as motivo:
            avisar(op_id, f"{motivo}: la operación sigue aprobada y se ejecutará al reanudar el flujo.")
            continue
        except ErrorBeloNoDisponible:
            avisar(op_id, "Belo no respondió al preparar la operación; sigue aprobada y se reintenta al reanudar.")
            continue
        except Exception as error:  # noqa: BLE001 — el núcleo ya la dejó por verificar; el flujo sigue
            avisar(op_id, f"error inesperado al ejecutar ({type(error).__name__}); queda por verificar con Belo.")
            continue

        if final.estado == EstadoOperacion.DESCONOCIDA:
            avisos.append(f"ejecutor: Belo no respondió al confirmar {op_id}; queda por verificar (reconciliación).")
        elif final.estado == EstadoOperacion.FALLIDA:
            avisos.append(f"ejecutor: Belo rechazó {op_id} ({(final.resultado or {}).get('error')}).")
    return avisos