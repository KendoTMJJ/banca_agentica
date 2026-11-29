"""¿Qué trae Belo en cada tipo de movimiento? Muestra la FORMA, nunca los datos.

Solo lectura (``belo_list_transactions`` y ``belo_get_transaction``, permiso "Consultar"). Agrupa
tus últimos movimientos por tipo (``deposit``, ``transfer``, ``swap``…) y, para cada tipo, lista
los nombres de los campos que trae (p. ej. ``receipt.counterparty.belotag``), en cuántos
movimientos aparece cada uno y de qué tipo es. Los valores NO se muestran, salvo:

- los de campos que son un código de Belo y no un dato personal (``type``, ``status``,
  ``direction``, ``addressType``…), y
- el SIGNO de los montos (positivo / negativo), que dice si un movimiento entra o sale.

Sirve para saber cómo llega un cobro (un depósito, o una transferencia de otro usuario de Belo)
y si trae algo fijo de quien paga (su belotag, su CVU, su dirección).

    uv run python -m backend.belo.inspeccionar

Necesita la sesión de Belo (``uv run python -m backend.belo.mcp_conexion``). Deja el mismo
resumen en ``<RUTA_DATOS>/inspeccion_movimientos.json`` (fuera del repo) para compartirlo.
"""

import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from backend import config

# Campos cuyo valor es un código de Belo (no un dato de la persona): se pueden mostrar.
CODIGOS_VISIBLES = {"type", "status", "direction", "side", "flow", "currency", "currencycode", "asset", "network",
                    "addresstype", "kind", "method", "rail", "channel", "category", "incoming", "isincoming",
                    "entrante", "operation", "operationtype"}
# Partes de un nombre de campo que suelen ser un identificador de quien paga.
PISTAS_IDENTIFICADOR = re.compile(
    r"(cvu|cbu|alias|address|belotag|tag|email|mail|wallet|account|iban|tax|cuit|cuil|document|userid|user_id|"
    r"sender|from|origin|source|payer)", re.IGNORECASE)
# Partes de un nombre de campo que podrían decir si un movimiento entra o sale.
PISTAS_DIRECCION = re.compile(r"(direction|side|flow|incoming|entrante|credit|debit|operation)", re.IGNORECASE)
CAMPOS_MONTO = ("amount", "netAmount", "grossAmount", "value")
MAX_DETALLES_POR_TIPO = 3


def _tipo(valor) -> str:
    if valor is None:
        return "nulo"
    if isinstance(valor, bool):
        return "sí/no"
    if isinstance(valor, (int, float)):
        return "número"
    if isinstance(valor, str):
        return "texto vacío" if not valor.strip() else "texto"
    if isinstance(valor, list):
        return "lista"
    return "objeto"


def _visible(clave: str, valor) -> str | None:
    if str(clave).lower() not in CODIGOS_VISIBLES:
        return None
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    return str(valor)[:40] if isinstance(valor, str) else None


def estructura(dato, prefijo: str = "") -> dict[str, tuple[str, str | None]]:
    """{ruta: (tipo, valor visible o None)}. Las listas se recorren con ``[]``."""
    rutas: dict[str, tuple[str, str | None]] = {}
    if isinstance(dato, dict):
        for clave, valor in dato.items():
            ruta = f"{prefijo}.{clave}" if prefijo else str(clave)
            if isinstance(valor, (dict, list)) and valor:
                rutas[ruta] = (_tipo(valor), None)
                rutas.update(estructura(valor, ruta))
            else:
                rutas[ruta] = (_tipo(valor), _visible(clave, valor))
    elif isinstance(dato, list):
        for elemento in dato[:5]:
            rutas.update(estructura(elemento, f"{prefijo}[]"))
    return rutas


def _datos(fila: dict) -> dict:
    return fila.get("data", fila) if isinstance(fila.get("data"), dict) else fila


def tipo_de(fila: dict) -> str:
    return str(_datos(fila).get("type") or "sin tipo")[:30]


def signo_del_monto(fila: dict) -> str:
    """"positivo", "negativo", "cero" o "sin monto": solo el signo, nunca el valor."""
    datos = _datos(fila)
    recibo = datos.get("receipt") if isinstance(datos.get("receipt"), dict) else {}
    for fuente in (datos, recibo):
        for campo in CAMPOS_MONTO:
            if fuente.get(campo) in (None, ""):
                continue
            try:
                monto = Decimal(str(fuente[campo]))
            except (InvalidOperation, ValueError):
                continue
            return "positivo" if monto > 0 else "negativo" if monto < 0 else "cero"
    return "sin monto"


def es_deposito(crudo: dict) -> bool:
    datos = _datos(crudo)
    tipo = str(datos.get("type") or "").lower()
    direccion = str(datos.get("direction") or datos.get("side") or "").lower()
    return tipo == "deposit" or direccion in {"in", "incoming", "credit", "received"}


def resumir(movimientos: list[dict]) -> dict:
    """Une la forma de varios movimientos: en cuántos aparece cada campo, su tipo y los códigos vistos."""
    apariciones: Counter[str] = Counter()
    tipos: dict[str, set[str]] = defaultdict(set)
    codigos: dict[str, set[str]] = defaultdict(set)
    for movimiento in movimientos:
        for ruta, (tipo, visible) in estructura(movimiento).items():
            apariciones[ruta] += 1
            tipos[ruta].add(tipo)
            if visible is not None:
                codigos[ruta].add(visible)
    campos = [{"campo": ruta, "en": apariciones[ruta], "tipo": sorted(tipos[ruta]), "codigos": sorted(codigos[ruta]) or None}
              for ruta in sorted(apariciones)]
    ultimo = lambda c: c["campo"].split(".")[-1]
    identificadores = [c["campo"] for c in campos
                       if PISTAS_IDENTIFICADOR.search(ultimo(c)) and "texto" in c["tipo"]
                       and not ultimo(c).lower().endswith(("type", "status"))]
    direccion = [c["campo"] for c in campos if PISTAS_DIRECCION.search(ultimo(c))]
    return {"revisados": len(movimientos), "campos": campos,
            "posibles_identificadores_de_quien_paga": identificadores, "posibles_campos_de_direccion": direccion,
            "signos_del_monto": dict(Counter(signo_del_monto(m) for m in movimientos))}


def imprimir(resumen: dict, titulo: str) -> None:
    print(f"--- {titulo}: {resumen['revisados']} revisado(s)")
    if not resumen["revisados"]:
        return
    if resumen["signos_del_monto"]:
        print("  Signo del monto: " + ", ".join(f"{s} {n}" for s, n in resumen["signos_del_monto"].items()))
    ancho = max(len(c["campo"]) for c in resumen["campos"])
    for c in resumen["campos"]:
        codigos = f"  valores: {', '.join(c['codigos'])}" if c["codigos"] else ""
        print(f"  {c['campo']:<{ancho}}  {c['en']:>2}/{resumen['revisados']}  {'/'.join(c['tipo'])}{codigos}")
    print("  Posibles identificadores de quien paga o recibe:")
    for campo in resumen["posibles_identificadores_de_quien_paga"] or ["(ninguno con texto)"]:
        print(f"    - {campo}")
    if resumen["posibles_campos_de_direccion"]:
        print(f"  Campos que podrían decir si entra o sale: {', '.join(resumen['posibles_campos_de_direccion'])}")
    print()


def _leer_transacciones(cliente, _lista) -> list[dict] | None:
    try:
        return [f for f in _lista(cliente._llamar("belo_list_transactions", {"limit": 100})) if isinstance(f, dict)]
    except Exception as error:  # noqa: BLE001 — solo el tipo: el mensaje podría traer datos de la cuenta
        print(f"  (Belo no respondió a la lista de movimientos: {type(error).__name__})")
        return None


def _detalles(cliente, filas: list[dict]) -> list[dict]:
    """El detalle de una transacción puede traer más campos que la lista."""
    detalles = []
    for fila in filas[:MAX_DETALLES_POR_TIPO]:
        id_ = _datos(fila).get("id")
        if not id_:
            continue
        try:
            detalle = cliente._llamar("belo_get_transaction", {"transactionId": str(id_)})
        except Exception as error:  # noqa: BLE001 — sin el detalle, igual queda la forma de la lista
            print(f"  (no pude leer el detalle de un movimiento: {type(error).__name__})")
            continue
        if isinstance(detalle, dict):
            detalles.append(detalle)
    return detalles


def main() -> None:
    from backend.belo.mcp import ClienteBeloMCP

    cliente = ClienteBeloMCP()
    try:
        inspeccionar(cliente)
    finally:
        cliente.cerrar()   # cierra la sesión MCP en orden (sin el traceback de anyio al salir)


def inspeccionar(cliente) -> None:
    from backend.belo.mcp import _lista

    filas = _leer_transacciones(cliente, _lista)
    if filas is None:
        print("No pude leer las transacciones de Belo. ¿Iniciaste sesión (backend.belo.mcp_conexion)?")
        return
    grupos: dict[str, list[dict]] = defaultdict(list)
    for fila in filas:
        grupos[tipo_de(fila)].append(fila)
    print(f"Movimientos leídos: {len(filas)}"
          + (f" (por tipo: {', '.join(f'{t} {len(g)}' for t, g in sorted(grupos.items(), key=lambda x: -len(x[1])))})"
             if filas else "") + "\n")
    if not filas:
        print("La cuenta no tiene movimientos. Hace falta al menos uno (p. ej. una transferencia recibida).")

    resumen = {"por_tipo": {}}
    for tipo, grupo in sorted(grupos.items()):
        lista, detalle = resumir(grupo), resumir(_detalles(cliente, grupo))
        resumen["por_tipo"][tipo] = {"lista": lista, "detalle": detalle}
        print(f"===== {tipo} =====")
        imprimir(lista, "En la LISTA")
        imprimir(detalle, "En el DETALLE")

    destino = config.ruta_datos() / "inspeccion_movimientos.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(resumen, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Resumen guardado en {destino} (solo nombres de campos, códigos y signos, sin datos personales).")


if __name__ == "__main__":
    main()
