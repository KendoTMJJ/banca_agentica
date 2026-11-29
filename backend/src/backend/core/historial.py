"""Historial de movimientos: lo que pasó en Belo los últimos meses, para que los agentes razonen.

Dos fuentes, siempre etiquetadas con ``origen``:
- ``belo``: los movimientos reales (``obtener_movimientos``), ya normalizados por el cliente.
- ``semilla``: tres meses de historial ficticio de Valentina (``belo/historial_semilla.json``),
  solo si ``HISTORIAL_SEMILLA=true``. Las fechas se calculan al leer, relativas a hoy.

El historial es SOLO LECTURA y solo sirve para entender el contexto. Los depósitos nuevos se
detectan en otro lado (``api/ingresos``) leyendo Belo directo: la semilla nunca es un ingreso.

Lo que sí usa el núcleo: ``pagos_fuera_del_agente`` encuentra los gastos fijos que la persona ya
pagó este mes por su cuenta (en la app de Belo), para no pagarlos dos veces. Es determinista:
transferencias salientes al destino del gasto fijo, en el mes, que no hizo nuestro ejecutor.
"""

import calendar
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from backend import config
from backend.belo import ErrorBeloNoDisponible
from backend.core.conciliaciones import clientes_por_movimiento, todos_los_belotags
from backend.core.idempotencia import gestor_idempotencia
from backend.core.ingresos import SIN_NOMBRE
from backend.core.modelos import Reglas, TipoOperacion, ahora
from backend.core.operaciones import listar_operaciones

ARCHIVO_SEMILLA = Path(__file__).resolve().parents[1] / "belo" / "historial_semilla.json"
MESES_DE_HISTORIAL = 3
# Una transferencia en estos estados ya salió (o va a salir sin que nadie más intervenga).
ESTADOS_PAGADOS = {"completada", "procesando"}


@dataclass(frozen=True)
class Historial:
    movimientos: list[dict]   # más recientes primero; cada uno con "origen": "belo" | "semilla"
    belo_respondio: bool


@dataclass(frozen=True)
class PagoFuera:
    """Un gasto fijo que la persona pagó por su cuenta este mes (no lo hizo el agente)."""

    comercio: str
    monto: Decimal
    moneda: str
    fecha: datetime
    id_movimiento: str
    origen: str


# ---------------------------------------------------------------- fechas


def leer_fecha(texto) -> datetime | None:
    """ISO-8601 → datetime con zona. None si no se entiende (un movimiento raro no rompe nada)."""
    if not isinstance(texto, str) or not texto:
        return None
    try:
        fecha = datetime.fromisoformat(texto)
    except ValueError:
        return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=config.zona_horaria())


def _fecha_semilla(meses_atras: int, dia: int, hoy: datetime) -> datetime:
    hoy = hoy.astimezone(config.zona_horaria())
    indice = hoy.year * 12 + hoy.month - 1 - meses_atras
    anio, mes = divmod(indice, 12)
    mes += 1
    dia = min(max(dia, 1), calendar.monthrange(anio, mes)[1])
    if meses_atras == 0:
        dia = min(dia, hoy.day)
    fecha = datetime(anio, mes, dia, 12, 0, tzinfo=hoy.tzinfo)
    return min(fecha, hoy - timedelta(minutes=1)) if meses_atras == 0 else fecha


def _mismo_mes(fecha: datetime, referencia: datetime) -> bool:
    zona = config.zona_horaria()
    fecha, referencia = fecha.astimezone(zona), referencia.astimezone(zona)
    return (fecha.year, fecha.month) == (referencia.year, referencia.month)


# ---------------------------------------------------------------- fuentes


def movimientos_semilla(hoy: datetime | None = None) -> list[dict]:
    """El historial ficticio con fechas de verdad, en la misma forma que los movimientos de Belo."""
    hoy = hoy or ahora()
    datos = json.loads(ARCHIVO_SEMILLA.read_text(encoding="utf-8"))
    movimientos = []
    for numero, crudo in enumerate(datos["movimientos"], start=1):
        fecha = _fecha_semilla(int(crudo["meses_atras"]), int(crudo["dia"]), hoy)
        movimiento = {
            "id": f"semilla-{numero}",
            "tipo": crudo["tipo"],
            "estado": "completada",
            "aprobacion": "aprobada",
            "moneda": crudo["moneda"],
            "monto": crudo["monto"],
            "fecha": fecha.isoformat(),
            "entrante": crudo["tipo"] == "deposito",
            "contraparte": crudo.get("contraparte"),
            "destino": crudo.get("destino"),
            "origen": "semilla",
        }
        for extra in ("moneda_destino", "monto_destino"):
            if crudo.get(extra):
                movimiento[extra] = crudo[extra]
        movimientos.append(movimiento)
    return movimientos


def obtener_historial(belo, hoy: datetime | None = None, meses: int = MESES_DE_HISTORIAL) -> Historial:
    """Movimientos de los últimos ``meses`` meses (Belo + semilla), más recientes primero.

    Si Belo no responde, devuelve lo que haya (la semilla) con ``belo_respondio=False``.
    """
    hoy = hoy or ahora()
    desde = _fecha_semilla(meses, 1, hoy).replace(hour=0)
    movimientos: list[dict] = []
    belo_respondio = True
    try:
        reales = belo.obtener_movimientos(desde=desde.isoformat(), limite=100)
        conciliados = clientes_por_movimiento()   # Belo no dijo quién pagó: lo confirmó la persona
        por_belotag = todos_los_belotags()        # el mismo cliente, siempre con el mismo nombre
        for m in reales:
            if not isinstance(m, dict):
                continue
            nombre = conciliados.get(str(m.get("id"))) or por_belotag.get(m.get("contraparte_belotag") or "")
            movimientos.append({**m, "origen": "belo", **({"contraparte": nombre} if nombre else {})})
    except (ErrorBeloNoDisponible, OSError, AttributeError):   # AttributeError: un cliente sin movimientos
        belo_respondio = False
    if config.historial_semilla():
        movimientos.extend(m for m in movimientos_semilla(hoy) if leer_fecha(m["fecha"]) >= desde)
    movimientos = [m for m in movimientos if leer_fecha(m.get("fecha")) is not None]
    movimientos.sort(key=lambda m: leer_fecha(m["fecha"]), reverse=True)
    return Historial(movimientos, belo_respondio)


# ---------------------------------------------------------------- lo que usa el núcleo


def _monto(texto) -> Decimal | None:
    try:
        valor = Decimal(str(texto))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return valor if valor.is_finite() and valor > 0 else None


def ids_de_belo_propios() -> set[str]:
    """Ids de transacciones de Belo que creó nuestro ejecutor (para no contarlas como "por fuera")."""
    ids = set()
    for op in listar_operaciones(limite=10_000):
        if op.tipo != TipoOperacion.PAGO:
            continue
        if op.resultado and op.resultado.get("id_belo"):
            ids.add(str(op.resultado["id_belo"]))
        reserva = gestor_idempotencia.obtener_estado(op.clave_idempotencia)
        if reserva and reserva.referencia_externa:   # p. ej. una 'desconocida' (timeout al confirmar)
            ids.add(str(reserva.referencia_externa))
    return ids


def pagos_fuera_del_agente(reglas: Reglas, movimientos: list[dict], referencia: datetime | None = None,
                           ids_propios: set[str] | None = None) -> list[PagoFuera]:
    """Gastos fijos pagados este mes por la persona por su cuenta: transferencias salientes,
    ya hechas, al destino del gasto fijo del mandato. Una por comercio (la primera del mes)."""
    referencia = referencia or ahora()
    ids_propios = ids_de_belo_propios() if ids_propios is None else ids_propios
    por_direccion = {g.destino.direccion: g for g in reglas.pagos.gastos_fijos if g.destino is not None}
    encontrados: dict[str, PagoFuera] = {}
    for mov in sorted(movimientos, key=lambda m: leer_fecha(m.get("fecha")) or referencia):
        gasto = por_direccion.get(mov.get("destino") or "")
        fecha, monto = leer_fecha(mov.get("fecha")), _monto(mov.get("monto"))
        if (gasto is None or mov.get("entrante") or mov.get("tipo") != "transferencia"
                or mov.get("estado") not in ESTADOS_PAGADOS or fecha is None or monto is None
                or str(mov.get("id")) in ids_propios or not _mismo_mes(fecha, referencia)
                or mov.get("moneda") != gasto.moneda.value or gasto.comercio in encontrados):
            continue
        encontrados[gasto.comercio] = PagoFuera(
            comercio=gasto.comercio, monto=monto, moneda=gasto.moneda.value, fecha=fecha,
            id_movimiento=str(mov.get("id")), origen=str(mov.get("origen") or "belo"))
    return list(encontrados.values())


def pagos_fuera_actuales(reglas: Reglas, belo, referencia: datetime | None = None) -> list[PagoFuera]:
    """``pagos_fuera_del_agente`` leyendo el historial ahora. Si Belo no responde, con la semilla."""
    return pagos_fuera_del_agente(reglas, obtener_historial(belo, referencia).movimientos, referencia)


def pagos_a_destino(movimientos: list[dict], direccion: str) -> list[dict]:
    """Transferencias salientes ya hechas a un destino, más recientes primero (para comparar montos)."""
    return [m for m in movimientos
            if m.get("destino") == direccion and not m.get("entrante") and m.get("tipo") == "transferencia"
            and m.get("estado") in ESTADOS_PAGADOS and _monto(m.get("monto")) is not None]


# ---------------------------------------------------------------- panorama del mes (para los agentes)


def acuerdos_de_cobro() -> dict[str, int]:
    """Qué día del mes quedó en pagar cada cliente (de la semilla; con Belo real, vacío)."""
    if not config.historial_semilla():
        return {}
    datos = json.loads(ARCHIVO_SEMILLA.read_text(encoding="utf-8")).get("acuerdos_de_cobro", {})
    return {nombre: int(dia) for nombre, dia in datos.items() if not nombre.startswith("_")}


def nombre_seguro(texto) -> str | None:
    """Nombre de una contraparte apto para mostrar o para el prompt: letras, números y poco más."""
    if not isinstance(texto, str):
        return None
    limpio = "".join(c for c in texto if c.isalnum() or c in " .&-").strip()
    return " ".join(limpio.split())[:40] or None


def _clave_mes(fecha: datetime) -> tuple[int, int]:
    fecha = fecha.astimezone(config.zona_horaria())
    return fecha.year, fecha.month


def _dos(valor: Decimal) -> str:
    return str(valor.quantize(Decimal("0.01")))


def panorama_del_mes(movimientos: list[dict], reglas: Reglas, hoy: datetime | None = None,
                     cobro_actual: dict | None = None) -> dict:
    """Lo que dice el historial sobre este mes, calculado en Python (los agentes razonan sobre esto).

    - ``clientes``: por cliente, cuántos meses pagó, su promedio, entre qué días suele pagar y,
      si hay un día acordado, cuántos días se atrasa en promedio.
    - ``cobros_esperados``: clientes habituales (pagaron 2 de los últimos meses) que este mes todavía
      no pagaron, con el monto estimado y entre qué días se espera.
    - ``gastos_proximos``: gastos fijos sin pagar este mes, con el día en que se suelen pagar.
    - ``cobro_actual``: si el cobro que llega es de un cliente habitual y cómo se compara.
    Solo cobros en dólares (USD/USDC): es lo que se reparte.
    """
    hoy = hoy or ahora()
    zona = config.zona_horaria()
    mes_actual = _clave_mes(hoy)
    acuerdos = acuerdos_de_cobro()

    por_cliente: dict[str, list[tuple[datetime, Decimal]]] = {}
    ingresos_por_mes: dict[tuple[int, int], Decimal] = {}
    for mov in movimientos:
        fecha, monto = leer_fecha(mov.get("fecha")), _monto(mov.get("monto"))
        if not mov.get("entrante") or mov.get("moneda") not in ("USD", "USDC") or fecha is None or monto is None:
            continue
        if mov.get("estado") not in (None, "completada"):
            continue
        ingresos_por_mes[_clave_mes(fecha)] = ingresos_por_mes.get(_clave_mes(fecha), Decimal(0)) + monto
        nombre = nombre_seguro(mov.get("contraparte"))
        if nombre is None or nombre == SIN_NOMBRE:
            continue   # sin conciliar: cuenta en el total del mes, pero no es de ningún cliente todavía
        por_cliente.setdefault(nombre, []).append((fecha, monto))

    clientes, esperados = [], []
    for nombre, cobros in sorted(por_cliente.items()):
        anteriores = [(f, m) for f, m in cobros if _clave_mes(f) != mes_actual]
        meses = {_clave_mes(f) for f, _ in anteriores}
        promedio = sum((m for _, m in anteriores), Decimal(0)) / len(anteriores) if anteriores else None
        dias = sorted(f.astimezone(zona).day for f, _ in anteriores)
        acordado = acuerdos.get(nombre)
        atraso = (round(sum(d - acordado for d in dias) / len(dias)) if dias and acordado else None)
        pago_este_mes = any(_clave_mes(f) == mes_actual for f, _ in cobros)
        fila = {"cliente": nombre, "meses_con_pago": len(meses),
                "promedio": _dos(promedio) if promedio is not None else None,
                "dias_habituales": [dias[0], dias[-1]] if dias else None,
                "dia_acordado": acordado, "atraso_promedio_dias": atraso, "pago_este_mes": pago_este_mes}
        clientes.append(fila)
        if len(meses) >= config.meses_minimos_historial() and not pago_este_mes and promedio is not None:
            esperados.append({"cliente": nombre, "monto_estimado": _dos(promedio),
                              "entre_dias": fila["dias_habituales"], "atraso_promedio_dias": atraso})

    meses_previos = [v for k, v in ingresos_por_mes.items() if k != mes_actual]
    promedio_mensual = sum(meses_previos, Decimal(0)) / len(meses_previos) if meses_previos else None

    fuera = pagos_fuera_del_agente(reglas, movimientos, hoy, ids_propios=set())
    pagados_fuera = {p.comercio for p in fuera}
    gastos = []
    for gasto in reglas.pagos.gastos_fijos:
        if gasto.comercio in pagados_fuera or gasto.destino is None:
            continue
        dias = sorted(leer_fecha(m["fecha"]).astimezone(zona).day for m in pagos_a_destino(movimientos, gasto.destino.direccion))
        dia = dias[len(dias) // 2] if dias else None
        gastos.append({"comercio": gasto.comercio, "monto": _dos(gasto.monto), "moneda": gasto.moneda.value,
                       "dia_habitual": dia,
                       "dias_restantes": (dia - hoy.astimezone(zona).day) if dia is not None else None})

    panorama = {
        "dia_del_mes": hoy.astimezone(zona).day,
        "ingreso_promedio_mensual_usd": _dos(promedio_mensual) if promedio_mensual is not None else None,
        "ingresos_este_mes_usd": _dos(ingresos_por_mes.get(mes_actual, Decimal(0))),
        "clientes": clientes,
        "cobros_esperados": esperados,
        "cobros_esperados_total_usd": _dos(sum((Decimal(c["monto_estimado"]) for c in esperados), Decimal(0))),
        "gastos_proximos": gastos,
        "pagos_por_fuera": [{"comercio": p.comercio, "monto": _dos(p.monto), "moneda": p.moneda,
                             "dia": p.fecha.astimezone(zona).day} for p in fuera],
        "meses_con_cobros": len(meses_previos),
    }
    if cobro_actual:
        actual = comparar_cobro(cobro_actual, clientes)
        panorama["cobro_actual"] = actual
        # El cobro que está llegando ya no es un cobro esperado.
        panorama["cobros_esperados"] = [c for c in esperados if c["cliente"] != actual["cliente"]]
        panorama["cobros_esperados_total_usd"] = _dos(sum(
            (Decimal(c["monto_estimado"]) for c in panorama["cobros_esperados"]), Decimal(0)))
    return panorama


def comparar_cobro(cobro: dict, clientes: list[dict]) -> dict:
    """¿El cobro que llegó es de un cliente habitual? ¿Más o menos que su promedio?"""
    nombre = nombre_seguro(cobro.get("cliente"))
    monto = _monto(cobro.get("monto"))
    fila = next((c for c in clientes if nombre and c["cliente"].lower() in nombre.lower()), None)
    if fila is None or fila["promedio"] is None or monto is None:
        # El nombre del evento es texto externo: solo se usa para buscar, nunca se devuelve.
        return {"cliente": None, "habitual": False, "promedio": None, "diferencia_pct": None}
    promedio = Decimal(fila["promedio"])
    diferencia = ((monto - promedio) / promedio * 100).quantize(Decimal("0.1"))
    return {"cliente": fila["cliente"], "habitual": fila["meses_con_pago"] >= config.meses_minimos_historial(), "promedio": fila["promedio"],
            "diferencia_pct": str(diferencia), "extraordinario": abs(diferencia) >= 25}
