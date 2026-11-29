"""Cliente de Belo real, sobre su MCP (https://b2b.belo.app/mcp).

Implementa la interfaz de belo/cliente.py (la misma que el simulador), traduciendo los códigos de
Belo a los nuestros (USDT → USD, ARGt → ARS…) y sus estados al español. Las escrituras van siempre
en dos pasos: cotizar (no mueve nada) y confirmar (Belo le pide a la persona que apruebe).

El resto del backend es síncrono y el MCP es asíncrono: la sesión vive en un hilo propio con su
event loop, y cada llamada espera su resultado con un tiempo máximo.

Seguridad: lo que responde Belo (nombres de contrapartes, descripciones) es dato externo; las
herramientas de este cliente nunca se le dan a un LLM.
"""

import asyncio
import json
import logging
import threading
import time
from decimal import Decimal, InvalidOperation

from backend import config
from backend.belo.cliente import (
    ErrorBeloNoDisponible,
    ErrorBeloRechazo,
    consulta_para_reconciliar,
)
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.mcp_conexion import ARCHIVO_TOKENS, SIN_LOGIN, sesion_belo

log = logging.getLogger("backend.belo.mcp")

# Código de Belo → nuestra moneda. BTC, ETH y SOL no forman parte del mandato: se ignoran.
CODIGOS_BELO = {
    "USDT": "USD", "USDC": "USDC", "ARGt": "ARS", "BRAt": "BRL", "MEXt": "MXN",
    "CHLt": "CLP", "COLt": "COP", "BOLt": "BOB", "PERt": "PEN",
}
CODIGO_DE_MONEDA = {moneda: codigo for codigo, moneda in CODIGOS_BELO.items()}

# Vocabulario de Belo → el nuestro (belo/cliente.py).
TIPOS = {"deposit": "deposito", "swap": "conversion", "transfer": "transferencia",
         "pix_payout": "pago_pix", "withdrawal": "retiro"}
ESTADOS = {"awaiting_approval": "esperando_aprobacion", "pending": "procesando",
           "success": "completada", "failed": "fallida"}
APROBACIONES = {"awaiting": "esperando", "approved": "aprobada", "rejected": "rechazada", "expired": "vencida"}
# Lecturas que varias pantallas piden a la vez (se reutilizan unos segundos).
LECTURAS_CACHEADAS = frozenset({"belo_get_balances", "belo_list_vaults", "belo_list_transactions"})
HERRAMIENTA_CONFIRMAR = {"conversion": "belo_confirm_swap", "transferencia": "belo_confirm_transfer"}


class ErrorBeloHerramienta(ErrorBeloNoDisponible):
    """Belo respondió con error (sin permiso, parámetro inválido…). Se trata como "no disponible":
    nada se da por hecho y quien llama puede reintentar o pedir aprobación."""


def _decimal(valor) -> Decimal | None:
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return numero if numero.is_finite() else None


def _contenido(resultado) -> dict | list | None:
    if getattr(resultado, "structuredContent", None) is not None:
        return resultado.structuredContent
    for bloque in getattr(resultado, "content", None) or []:
        if getattr(bloque, "type", "") == "text":
            try:
                return json.loads(bloque.text)
            except (json.JSONDecodeError, TypeError):
                return None
    return None


def _lista(datos) -> list:
    if isinstance(datos, dict):
        datos = datos.get("data", [])
    return datos if isinstance(datos, list) else []


def _primero(*valores):
    return next((v for v in valores if v not in (None, "")), None)


def normalizar_transaccion(crudo: dict) -> dict:
    """Una transacción de Belo en nuestra forma (belo/cliente.py).

    La forma exacta de cada tipo se verifica con transacciones reales: por eso se leen varios
    nombres posibles. ``entrante`` es True solo si es claramente un ingreso (un depósito, o una
    transferencia marcada como entrante).
    """
    datos = crudo.get("data", crudo) if isinstance(crudo.get("data"), dict) else crudo
    recibo = datos.get("receipt") or {}
    contraparte = recibo.get("counterparty") if isinstance(recibo.get("counterparty"), dict) else {}
    metadatos = datos.get("metadata") or {}
    aprobacion = datos.get("approval") if isinstance(datos.get("approval"), dict) else {}
    codigo = _primero(datos.get("currency"), datos.get("currencyCode"), datos.get("asset"))
    monto = _decimal(_primero(datos.get("amount"), recibo.get("netAmount"), datos.get("netAmount")))
    tipo_belo = str(datos.get("type") or "")
    direccion = str(datos.get("direction") or datos.get("side") or "").lower()
    estado_belo = str(datos.get("status") or "")
    return {
        "id": str(datos.get("id") or ""),
        "tipo": TIPOS.get(tipo_belo, tipo_belo),
        "estado": ESTADOS.get(estado_belo, estado_belo),
        "aprobacion": APROBACIONES.get(aprobacion.get("status"), aprobacion.get("status")),
        "codigo_belo": codigo,
        "moneda": CODIGOS_BELO.get(codigo),
        "monto": str(abs(monto)) if monto is not None else None,   # texto, como toda la interfaz
        "fecha": _primero(datos.get("createdAt"), datos.get("date"), datos.get("created_at")),
        "contraparte": contraparte.get("name"),
        # Identificador fijo de quien paga, cuando es otro usuario de Belo (sirve para conciliar).
        "contraparte_belotag": contraparte.get("belotag"),
        "destino": metadatos.get("address"),
        "entrante": tipo_belo == "deposit" or direccion in {"in", "incoming", "credit", "received"},
    }


class ClienteBeloMCP:
    """Una sola sesión MCP por proceso (obtener_belo() devuelve una única instancia)."""

    def __init__(self, abrir_sesion=sesion_belo, exigir_login: bool = True,
                 segundos: float | None = None) -> None:
        self._abrir_sesion = abrir_sesion
        self._exigir_login = exigir_login
        self._segundos = segundos if segundos is not None else config.belo_mcp_segundos_llamada()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sesion = None
        self._tarea_sesion: asyncio.Task | None = None
        self._cerrar_evento: asyncio.Event | None = None
        self._candado = threading.Lock()
        self._candado_sesion: asyncio.Lock | None = None   # se crea dentro del loop de la sesión
        # Lecturas recientes: varias pantallas piden lo mismo a la vez; Belo se consulta una vez.
        self._cache: dict[tuple[str, str], tuple[float, object]] = {}
        self._candado_cache = threading.Lock()

    # ---------------------------------------------------------------- la sesión, en su propio hilo

    def _loop_activo(self) -> asyncio.AbstractEventLoop:
        with self._candado:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._loop.run_forever, name="belo-mcp", daemon=True).start()
            return self._loop

    async def _mantener_sesion(self, lista: asyncio.Future, cerrar: asyncio.Event) -> None:
        """Abre la sesión y la mantiene abierta hasta ``cerrar``. La abre y la cierra la MISMA tarea:
        anyio (que usa el SDK de MCP) no permite salir de su contexto desde otra tarea."""
        try:
            async with self._abrir_sesion() as sesion:
                if not lista.done():
                    lista.set_result(sesion)
                await cerrar.wait()
        except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001 - quien espera la sesión recibe el error
            if not lista.done():
                lista.set_exception(error)
            elif not isinstance(error, asyncio.CancelledError):
                log.debug("La sesión con Belo no cerró limpia (%s)", type(error).__name__)

    async def _obtener_sesion(self):
        """La sesión abierta, o la abre. Con candado: si llegan varias llamadas juntas sin sesión,
        se abre UNA (antes cada una abría la suya, una pisaba a la otra y alguna fallaba con 503)."""
        if self._candado_sesion is None:
            self._candado_sesion = asyncio.Lock()
        async with self._candado_sesion:
            vence = getattr(self._sesion, "belo_vence", None)
            if self._sesion is not None and vence is not None and vence - time.time() < 60:
                # Sesión abierta con un token delegado que está por vencer: se reabre con uno fresco
                # ANTES de llamar (si no, la primera llamada de cada hora fallaría con 401).
                await self._cerrar_sesion()
            if self._sesion is None:
                lista = asyncio.get_running_loop().create_future()
                self._cerrar_evento = asyncio.Event()
                self._tarea_sesion = asyncio.create_task(self._mantener_sesion(lista, self._cerrar_evento))
                self._sesion = await lista
            return self._sesion

    async def _cerrar_sesion(self) -> None:
        tarea, evento = self._tarea_sesion, self._cerrar_evento
        self._sesion, self._tarea_sesion, self._cerrar_evento = None, None, None
        if evento is not None:
            evento.set()
        if tarea is not None:
            try:
                await asyncio.wait_for(tarea, timeout=5)
            except Exception:  # noqa: BLE001 - al descartar una sesión rota no importa cómo cierra
                log.debug("La sesión con Belo no cerró limpia")

    def cerrar(self) -> None:
        """Cierra la sesión con Belo y su hilo (al terminar un script o al apagar la API)."""
        with self._candado_cache:
            self._cache.clear()
        loop = self._loop
        if loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._cerrar_sesion(), loop).result(timeout=10)
        except Exception:  # noqa: BLE001 - se está cerrando: no hay nada más que hacer
            log.debug("No se pudo cerrar la sesión con Belo")
        finally:
            loop.call_soon_threadsafe(loop.stop)
            self._loop = None

    async def _llamar_async(self, herramienta: str, argumentos: dict, escritura: bool = False):
        try:
            sesion = await self._obtener_sesion()
            resultado = await sesion.call_tool(herramienta, argumentos)
        except Exception:
            await self._cerrar_sesion()   # la próxima llamada abre una sesión nueva
            raise
        if getattr(resultado, "isError", False):
            # Solo el nombre de la herramienta: el texto del error podría traer datos de la cuenta.
            # En una escritura es un "no" definitivo de Belo (nada se movió); en una lectura, se trata
            # como "no disponible" para que nada se dé por hecho.
            if escritura:
                raise ErrorBeloRechazo(f"Belo rechazó {herramienta}")
            raise ErrorBeloHerramienta(f"Belo respondió con error en {herramienta}")
        return _contenido(resultado)

    def _llamar(self, herramienta: str, argumentos: dict | None = None, escritura: bool = False):
        """Llama a una herramienta de Belo. Las lecturas de saldos, alcancías y movimientos se
        reutilizan unos segundos (BELO_CACHE_LECTURAS_SEGUNDOS); cualquier escritura las borra, así
        que nada decide con un saldo de antes de mover plata."""
        if escritura:
            with self._candado_cache:
                self._cache.clear()
            return self._llamar_belo(herramienta, argumentos, escritura)
        if herramienta not in LECTURAS_CACHEADAS:
            return self._llamar_belo(herramienta, argumentos, escritura)
        clave = (herramienta, json.dumps(argumentos or {}, sort_keys=True))
        ahora = time.monotonic()
        with self._candado_cache:
            guardado = self._cache.get(clave)
            if guardado and guardado[0] > ahora:
                return guardado[1]
        valor = self._llamar_belo(herramienta, argumentos, escritura)
        segundos = config.belo_cache_lecturas_segundos()
        if segundos > 0:
            with self._candado_cache:
                self._cache[clave] = (time.monotonic() + segundos, valor)
        return valor

    def _llamar_belo(self, herramienta: str, argumentos: dict | None = None, escritura: bool = False):
        if self._exigir_login and not ARCHIVO_TOKENS.exists():
            raise ErrorBeloNoDisponible(SIN_LOGIN)
        futuro = asyncio.run_coroutine_threadsafe(self._llamar_async(herramienta, argumentos or {}, escritura),
                                                  self._loop_activo())
        try:
            return futuro.result(timeout=self._segundos)
        except (ErrorBeloNoDisponible, ErrorBeloRechazo):
            raise
        except TimeoutError as error:
            futuro.cancel()
            raise ErrorBeloNoDisponible(f"Belo no respondió a tiempo ({herramienta})") from error
        except Exception as error:
            log.warning("Falló la llamada %s a Belo (%s)", herramienta, type(error).__name__)
            raise ErrorBeloNoDisponible(f"No se pudo hablar con Belo ({herramienta})") from error

    # ---------------------------------------------------------------- lecturas

    def obtener_saldos(self) -> list[dict]:
        """Un saldo por moneda del mandato, en la cuenta de la convención (cuenta_<moneda>)."""
        saldos = []
        for fila in _lista(self._llamar("belo_get_balances")):
            moneda = CODIGOS_BELO.get(fila.get("currencyCode"))
            disponible = _decimal(fila.get("available"))
            if moneda is None or disponible is None:
                continue
            saldos.append({"cuenta": f"cuenta_{moneda.lower()}", "moneda": moneda, "disponible": str(disponible)})
        return saldos

    def obtener_rendimientos(self) -> dict[str, str]:
        """Tasa anual de rendimiento por moneda (texto, p. ej. "35.00%"), para explicar el ahorro."""
        tasas = {}
        for fila in _lista(self._llamar("belo_get_balances")):
            moneda = CODIGOS_BELO.get(fila.get("currencyCode"))
            if moneda and isinstance(fila.get("yield"), dict) and fila["yield"].get("rate"):
                tasas[moneda] = str(fila["yield"]["rate"])
        return tasas

    def obtener_cotizacion(self, de: str, a: str) -> dict:
        """La API pública de Belo (con caché y respaldo), igual que antes."""
        return fuente_cotizaciones.obtener(de, a)

    def obtener_alcancias(self, moneda: str | None = None) -> list[dict]:
        """Las alcancías de la cuenta. El MCP solo deja leerlas: depositar lo hace la persona."""
        argumentos = {"currencyCode": CODIGO_DE_MONEDA.get(moneda, moneda)} if moneda else {}
        alcancias = []
        for fila in _lista(self._llamar("belo_list_vaults", argumentos)):
            detalles = fila.get("details") if isinstance(fila.get("details"), dict) else {}
            saldo = fila.get("balance")
            if isinstance(saldo, dict):
                saldo = saldo.get("amount") or saldo.get("available")
            codigo = fila.get("currencyCode") or fila.get("currency")
            alcancias.append({
                "id": str(fila.get("id") or ""),
                "nombre": str(detalles.get("name") or fila.get("name") or ""),
                "moneda": CODIGOS_BELO.get(codigo),
                "saldo": str(_decimal(saldo)) if _decimal(saldo) is not None else None,
                "rendimiento": fila.get("rate"),
            })
        return alcancias

    def obtener_movimientos(self, desde: str | None = None, tipo: str | None = None, limite: int = 50) -> list[dict]:
        """Movimientos reales, más recientes primero, ya normalizados."""
        argumentos: dict = {"limit": max(1, min(limite, 100))}
        if desde:
            argumentos["from"] = desde
        tipo_belo = next((k for k, v in TIPOS.items() if v == tipo), None) if tipo else None
        if tipo_belo:
            argumentos["type"] = tipo_belo
        return [normalizar_transaccion(f) for f in _lista(self._llamar("belo_list_transactions", argumentos))
                if isinstance(f, dict)]

    def obtener_transaccion(self, id_transaccion: str) -> dict:
        datos = self._llamar("belo_get_transaction", {"transactionId": id_transaccion})
        return normalizar_transaccion(datos if isinstance(datos, dict) else {})

    def consultar_operacion(self, clave: str) -> dict:
        """Para la reconciliación: la clave es el id de la transacción cotizada.

        Si Belo no responde o responde con error, se propaga como "no disponible": la operación
        sigue por verificar. Nunca se la da por no ejecutada sin una respuesta clara.
        """
        return consulta_para_reconciliar(self.obtener_transaccion(clave))

    # ---------------------------------------------------------------- escrituras en dos pasos

    def cotizar_conversion(self, de: str, a: str, monto: str) -> dict:
        """Dólares → moneda local. No mueve nada: devuelve la cotización con su id y vencimiento."""
        origen, destino = CODIGO_DE_MONEDA.get(de), CODIGO_DE_MONEDA.get(a)
        if origen is None or destino is None or de not in ("USD", "USDC") or a in ("USD", "USDC"):
            raise ErrorBeloRechazo("parametro_invalido")
        datos = self._llamar("belo_preview_swap", {
            "pairCode": f"{origen}/{destino}", "type": "SELL", "quoteAmount": str(monto), "quoteCurrency": origen,
        }, escritura=True)
        datos = datos.get("data", datos) if isinstance(datos, dict) else {}
        return {
            "id": str(datos.get("id") or ""), "tipo": "conversion", "estado": "cotizada", "aprobacion": None,
            "moneda": de, "monto": str(monto), "moneda_destino": a,
            "monto_destino": _primero(datos.get("receiveAmount"), datos.get("baseAmount"), datos.get("toAmount")),
            "precio": _primero(datos.get("price"), datos.get("exchangeRate")),
            "comision": datos.get("fee"), "vence": datos.get("expiresAt"),
        }

    def cotizar_transferencia(self, destino: str, tipo_destino: str, monto: str, moneda: str) -> dict:
        """A un alias, CBU, CVU, belotag o mail. No mueve nada."""
        codigo = CODIGO_DE_MONEDA.get(moneda)
        if codigo is None:
            raise ErrorBeloRechazo("parametro_invalido")
        datos = self._llamar("belo_preview_transfer", {
            "address": destino, "addressType": tipo_destino, "quoteAmount": str(monto),
            "currency": codigo, "quoteCurrency": codigo,
        }, escritura=True)
        datos = datos.get("data", datos) if isinstance(datos, dict) else {}
        return {
            "id": str(datos.get("id") or ""), "tipo": "transferencia", "estado": "cotizada", "aprobacion": None,
            "moneda": moneda, "monto": str(monto), "destino": destino, "tipo_destino": tipo_destino,
            "comision": datos.get("fee"), "vence": datos.get("expiresAt"), "debitos": datos.get("debits"),
        }

    def confirmar_operacion(self, id_transaccion: str, tipo: str) -> dict:
        """Belo le pide a la persona que la apruebe (en la app o en un link). No espera la respuesta:
        cómo terminó se consulta después con obtener_transaccion()."""
        herramienta = HERRAMIENTA_CONFIRMAR.get(tipo)
        if herramienta is None:
            raise ErrorBeloRechazo("parametro_invalido")
        datos = self._llamar(herramienta, {"transactionId": id_transaccion}, escritura=True)
        datos = datos.get("data", datos) if isinstance(datos, dict) else {}
        return {
            "id": id_transaccion, "tipo": tipo,
            "estado": ESTADOS.get(str(datos.get("status") or ""), "esperando_aprobacion"),
            "aprobacion": "esperando",
            "link": _primero(datos.get("url"), datos.get("link"), datos.get("approvalUrl")),
            "vence_aprobacion": _primero(datos.get("approvalExpiresAt"), datos.get("expiresAt")),
        }
