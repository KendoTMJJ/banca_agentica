"""¿Qué trae Belo en un depósito recibido? Muestra la FORMA, nunca los datos.

Solo lectura (``belo_list_transactions`` y ``belo_get_transaction``, permiso "Consultar"). Recorre
tus últimos depósitos y lista los nombres de los campos que trae cada uno (p. ej.
``receipt.counterparty.cvu``), en cuántos depósitos aparece cada campo y de qué tipo es. Los
valores NO se muestran, salvo los de campos que son un código de Belo y no un dato personal
(``type``, ``status``, ``currency``, ``addressType``…).

    uv run python -m backend.belo.inspeccionar

Necesita la sesión de Belo (``uv run python -m backend.belo.mcp_conexion``). Deja el mismo
resumen en ``<RUTA_DATOS>/inspeccion_depositos.json`` (fuera del repo) para compartirlo.
"""

import json
import re
from collections import Counter, defaultdict

from backend import config

# Campos cuyo valor es un código de Belo (no un dato de la persona): se pueden mostrar.
CODIGOS_VISIBLES = {"type", "status", "direction", "side", "currency", "currencycode", "asset", "network",
                    "addresstype", "kind", "method", "rail", "channel", "category"}
# Partes de un nombre de campo que suelen ser un identificador de quien paga.
PISTAS_IDENTIFICADOR = re.compile(
    r"(cvu|cbu|alias|address|belotag|tag|email|mail|wallet|account|iban|tax|cuit|cuil|document|userid|user_id|"
    r"sender|from|origin|source|payer)", re.IGNORECASE)
MAX_DETALLES = 5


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
                visible = str(valor)[:40] if str(clave).lower() in CODIGOS_VISIBLES and isinstance(valor, str) else None
                rutas[ruta] = (_tipo(valor), visible)
    elif isinstance(dato, list):
        for elemento in dato[:5]:
            rutas.update(estructura(elemento, f"{prefijo}[]"))
    return rutas


def es_deposito(crudo: dict) -> bool:
    datos = crudo.get("data", crudo) if isinstance(crudo.get("data"), dict) else crudo
    tipo = str(datos.get("type") or "").lower()
    direccion = str(datos.get("direction") or datos.get("side") or "").lower()
    return tipo == "deposit" or direccion in {"in", "incoming", "credit", "received"}


def resumir(depositos: list[dict]) -> dict:
    """Une la forma de varios depósitos: en cuántos aparece cada campo, su tipo y los códigos vistos."""
    apariciones: Counter[str] = Counter()
    tipos: dict[str, set[str]] = defaultdict(set)
    codigos: dict[str, set[str]] = defaultdict(set)
    for deposito in depositos:
        for ruta, (tipo, visible) in estructura(deposito).items():
            apariciones[ruta] += 1
            tipos[ruta].add(tipo)
            if visible is not None:
                codigos[ruta].add(visible)
    campos = [{"campo": ruta, "en_depositos": apariciones[ruta], "tipo": sorted(tipos[ruta]),
               "codigos": sorted(codigos[ruta]) or None}
              for ruta in sorted(apariciones)]
    candidatos = [c["campo"] for c in campos
                  if PISTAS_IDENTIFICADOR.search(c["campo"].split(".")[-1]) and "texto" in c["tipo"]
                  and not c["campo"].split(".")[-1].lower().endswith(("type", "status"))]
    return {"depositos_revisados": len(depositos), "campos": campos, "posibles_identificadores_de_quien_paga": candidatos}


def imprimir(resumen: dict) -> None:
    print(f"Depósitos revisados: {resumen['depositos_revisados']}\n")
    if not resumen["depositos_revisados"]:
        print("No encontré depósitos. Hace falta al menos uno recibido en la cuenta para ver su forma.")
        return
    ancho = max(len(c["campo"]) for c in resumen["campos"])
    for c in resumen["campos"]:
        codigos = f"  valores: {', '.join(c['codigos'])}" if c["codigos"] else ""
        print(f"  {c['campo']:<{ancho}}  {c['en_depositos']:>2}/{resumen['depositos_revisados']}  "
              f"{'/'.join(c['tipo'])}{codigos}")
    print("\nPosibles identificadores de quien paga (revisar a mano):")
    for campo in resumen["posibles_identificadores_de_quien_paga"] or ["(ninguno: solo vendría el nombre)"]:
        print(f"  - {campo}")


def _tipo_de(fila: dict) -> str:
    datos = fila.get("data", fila) if isinstance(fila.get("data"), dict) else fila
    return str(datos.get("type") or "sin tipo")[:30]


def _leer_transacciones(cliente, _lista) -> list[dict] | None:
    """Primero con el filtro de depósitos; si Belo no lo acepta o no trae nada, sin filtro."""
    for argumentos in ({"limit": 100, "type": "deposit"}, {"limit": 100}):
        try:
            filas = [f for f in _lista(cliente._llamar("belo_list_transactions", argumentos)) if isinstance(f, dict)]
        except Exception as error:  # noqa: BLE001 — solo el tipo: el mensaje podría traer datos de la cuenta
            print(f"  (Belo no respondió a la lista con {sorted(argumentos)}: {type(error).__name__})")
            continue
        if filas or "type" not in argumentos:
            return filas
    return None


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
    tipos = Counter(_tipo_de(f) for f in filas)
    print(f"Transacciones leídas: {len(filas)}"
          + (f" (por tipo: {', '.join(f'{t} {n}' for t, n in tipos.most_common())})" if filas else "") + "\n")
    depositos = [f for f in filas if es_deposito(f)]

    # El detalle de una transacción puede traer más campos que la lista.
    detalles = []
    for fila in depositos[:MAX_DETALLES]:
        datos = fila.get("data", fila) if isinstance(fila.get("data"), dict) else fila
        if not datos.get("id"):
            continue
        try:
            detalle = cliente._llamar("belo_get_transaction", {"transactionId": str(datos["id"])})
        except Exception as error:  # noqa: BLE001 — sin el detalle, igual queda la forma de la lista
            print(f"  (no pude leer el detalle de un depósito: {type(error).__name__})")
            continue
        if isinstance(detalle, dict):
            detalles.append(detalle)

    resumen = {"lista": resumir(depositos), "detalle": resumir(detalles)}
    print("=== Forma en la LISTA de transacciones ===")
    imprimir(resumen["lista"])
    print("\n=== Forma en el DETALLE de cada transacción ===")
    imprimir(resumen["detalle"])

    destino = config.ruta_datos() / "inspeccion_depositos.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(resumen, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nResumen guardado en {destino} (solo nombres de campos y códigos, sin datos personales).")


if __name__ == "__main__":
    main()
