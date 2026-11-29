"""El servicio de sesiones (el ``SessionsService`` de NestJS, persistido y con delegación de Belo).

- ``iniciar``: createOrReconnect por dispositivo, con el login que hizo el frontend con Belo.
- ``renovar``: el frontend cambia su token de renovación por un JWT nuevo (y otro token: rotación).
- ``autorizar_sesion``: la sesión del JWT sigue vigente; ``tocar`` registra la actividad.
- ``cerrar``: en este dispositivo o en todos.
- ``token_belo``: el token de acceso a Belo de una persona, renovado con su delegación (lo usan el
  cliente MCP y los vigías). Nunca sale de este módulo hacia el frontend.
- ``purgar``: las sesiones cuyo token de renovación venció sin usarse pasan a ``expirada``.

Los eventos del ciclo de vida (los ``SessionEvents`` de NestJS) van a la bitácora de la persona.
"""

import hashlib
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend import config, contexto
from backend.belo.cliente import ErrorBeloNoDisponible
from backend.sesiones import almacen, belo_oauth, llaves, tokens

log = logging.getLogger("backend.sesiones")

SEGUNDOS_ENTRE_TOQUES = 60          # la actividad se escribe como mucho una vez por minuto
MARGEN_TOKEN_BELO = 60              # un token de Belo que vence en menos de esto se renueva antes


class SesionInvalida(Exception):
    """Sesión inexistente, cerrada, revocada o vencida (HTTP 401)."""


class SinDelegacion(ErrorBeloNoDisponible):
    """La persona no tiene ninguna sesión vigente con la que actuar en Belo (que vuelva a iniciar sesión).
    Hereda de ErrorBeloNoDisponible: los agentes ya saben esperar a que Belo vuelva."""


@dataclass(frozen=True)
class Inicio:
    usuario_id: str
    sesion_id: str
    email: str | None
    token_acceso: str
    expira_en: int
    token_renovacion: str


# ---------------------------------------------------------------- identidad


def usuario_id_de(sub: str) -> str:
    """Id estable y apto para una carpeta: no expone el ``sub`` de Belo en rutas ni en logs."""
    return hashlib.sha256(f"{config.belo_auth_url()}|{sub}".encode()).hexdigest()[:32]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _evento(usuario_id: str, sesion_id: str, tipo: str, mensaje: str) -> None:
    """Al registro de la persona (su bitácora). Nunca rompe el flujo de la sesión."""
    try:
        from backend.core.bitacora import (
            registrar_evento,  # tardío: core arrastra la base de la persona
        )

        with contexto.como_usuario(usuario_id):
            registrar_evento(f"sesion:{sesion_id}", tipo, mensaje)
    except Exception:
        log.exception("No se pudo registrar %s en la bitácora", tipo)


def _nueva_renovacion() -> tuple[str, str, str]:
    token = secrets.token_urlsafe(32)
    vence = (datetime.now(UTC) + timedelta(days=config.sesion_dias_renovacion())).isoformat()
    return token, _hash(token), vence


# ---------------------------------------------------------------- caché de tokens de Belo (en memoria)

_tokens_belo: dict[str, tuple[str, float]] = {}       # usuario → (access_token, vence en epoch)
_candados_usuario: dict[str, threading.Lock] = {}
_candado_candados = threading.Lock()


def _candado_de(usuario_id: str) -> threading.Lock:
    with _candado_candados:
        return _candados_usuario.setdefault(usuario_id, threading.Lock())


def _guardar_token_belo(usuario_id: str, access: str, vence: float) -> None:
    _tokens_belo[usuario_id] = (access, vence)


# ---------------------------------------------------------------- ciclo de vida


def iniciar(belo_access: str, belo_refresh: str, client_id: str, dispositivo_id: str,
            dispositivo: str = "") -> Inicio:
    """El frontend terminó el login con Belo. Confirma el token, registra a la persona y la sesión de
    este dispositivo (la reutiliza si ya había una vigente) y emite los tokens propios."""
    if not (belo_refresh and client_id and dispositivo_id):
        raise SesionInvalida("faltan datos del login")
    datos = belo_oauth.leer_datos(belo_access)
    belo_oauth.confirmar(belo_access)
    usuario_id = usuario_id_de(str(datos["sub"]))
    email = datos.get("email") if isinstance(datos.get("email"), str) else None
    roles = datos.get("roles") if isinstance(datos.get("roles"), list) else []
    renovacion, hash_renovacion, vence = _nueva_renovacion()
    momento = almacen.ahora()
    with almacen.transaccion() as con:
        con.execute(
            "INSERT INTO usuarios (id, sub, email, creado_en, ultimo_acceso) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET email = excluded.email, ultimo_acceso = excluded.ultimo_acceso",
            (usuario_id, str(datos["sub"]), email, momento, momento))
        previa = con.execute("SELECT id FROM sesiones WHERE usuario_id = ? AND dispositivo_id = ? AND estado = 'vigente'",
                             (usuario_id, dispositivo_id)).fetchone()
        cifrado = llaves.cifrar(belo_refresh)
        if previa:
            sesion_id = previa["id"]
            con.execute(
                "UPDATE sesiones SET client_id = ?, belo_refresh_cifrado = ?, renovacion_hash = ?, "
                "renovacion_vence = ?, roles_json = ?, ultima_actividad = ?, dispositivo = ? WHERE id = ?",
                (client_id, cifrado, hash_renovacion, vence, json.dumps(roles), momento, dispositivo[:120], sesion_id))
        else:
            sesion_id = str(uuid4())
            con.execute(
                "INSERT INTO sesiones (id, usuario_id, dispositivo_id, dispositivo, client_id, belo_refresh_cifrado, "
                "renovacion_hash, renovacion_vence, estado, roles_json, creado_en, ultima_actividad) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'vigente', ?, ?, ?)",
                (sesion_id, usuario_id, dispositivo_id, dispositivo[:120], client_id, cifrado,
                 hash_renovacion, vence, json.dumps(roles), momento, momento))
    _guardar_token_belo(usuario_id, belo_access, float(datos["exp"]))
    _evento(usuario_id, sesion_id, "sesion_iniciada" if not previa else "sesion_reconectada",
            f"Iniciaste sesión{f' en {dispositivo[:60]}' if dispositivo else ''}.")
    acceso, vida = tokens.emitir(usuario_id, sesion_id, email)
    return Inicio(usuario_id, sesion_id, email, acceso, vida, renovacion)


def renovar(token_renovacion: str) -> Inicio:
    """Cambia el token de renovación por un JWT nuevo y otro token (el usado deja de servir)."""
    nuevo, hash_nuevo, vence = _nueva_renovacion()
    with almacen.transaccion() as con:
        fila = con.execute(
            "SELECT s.*, u.email FROM sesiones s JOIN usuarios u ON u.id = s.usuario_id WHERE renovacion_hash = ?",
            (_hash(token_renovacion or ""),)).fetchone()
        if fila is None or fila["estado"] != "vigente":
            raise SesionInvalida("token de renovación inválido")
        if fila["renovacion_vence"] <= almacen.ahora():
            con.execute("UPDATE sesiones SET estado = 'expirada', terminada_en = ?, motivo = ? WHERE id = ?",
                        (almacen.ahora(), "el token de renovación venció", fila["id"]))
            raise SesionInvalida("la sesión venció")
        con.execute("UPDATE sesiones SET renovacion_hash = ?, renovacion_vence = ?, ultima_actividad = ? WHERE id = ?",
                    (hash_nuevo, vence, almacen.ahora(), fila["id"]))
    acceso, vida = tokens.emitir(fila["usuario_id"], fila["id"], fila["email"])
    return Inicio(fila["usuario_id"], fila["id"], fila["email"], acceso, vida, nuevo)


_ultimo_toque: dict[str, float] = {}


def autorizar_sesion(token_acceso: str) -> dict:
    """Los datos del JWT si la sesión sigue vigente (una sesión cerrada corta el JWT al instante)."""
    datos = tokens.verificar(token_acceso)
    with almacen.conexion() as con:
        fila = con.execute("SELECT estado, usuario_id FROM sesiones WHERE id = ?", (datos["sid"],)).fetchone()
    if fila is None or fila["estado"] != "vigente" or fila["usuario_id"] != datos["sub"]:
        raise SesionInvalida("la sesión ya no está vigente")
    tocar(datos["sid"])
    return datos


def tocar(sesion_id: str) -> None:
    """Registra la actividad (el ``touch`` de NestJS), sin escribir en cada petición."""
    ahora_s = time.monotonic()
    if ahora_s - _ultimo_toque.get(sesion_id, 0) < SEGUNDOS_ENTRE_TOQUES:
        return
    _ultimo_toque[sesion_id] = ahora_s
    with almacen.conexion() as con:
        con.execute("UPDATE sesiones SET ultima_actividad = ? WHERE id = ?", (almacen.ahora(), sesion_id))


def cerrar(usuario_id: str, sesion_id: str, todas: bool = False) -> int:
    """Cierra la sesión de este dispositivo (o todas las de la persona). Devuelve cuántas cerró."""
    with almacen.transaccion() as con:
        if todas:
            cursor = con.execute("UPDATE sesiones SET estado = 'cerrada', terminada_en = ?, motivo = ? "
                                 "WHERE usuario_id = ? AND estado = 'vigente'",
                                 (almacen.ahora(), "cerró sesión en todos los dispositivos", usuario_id))
        else:
            cursor = con.execute("UPDATE sesiones SET estado = 'cerrada', terminada_en = ?, motivo = ? "
                                 "WHERE id = ? AND usuario_id = ? AND estado = 'vigente'",
                                 (almacen.ahora(), "cerró sesión", sesion_id, usuario_id))
        quedan = con.execute("SELECT COUNT(*) FROM sesiones WHERE usuario_id = ? AND estado = 'vigente'",
                             (usuario_id,)).fetchone()[0]
    if cursor.rowcount:
        _evento(usuario_id, sesion_id, "sesion_cerrada",
                "Cerraste sesión en todos tus dispositivos." if todas else "Cerraste sesión en este dispositivo.")
    if not quedan:
        _soltar_usuario(usuario_id)
    return cursor.rowcount


def _soltar_usuario(usuario_id: str) -> None:
    """Sin sesiones vigentes: se olvida su token de Belo y se cierra su cliente MCP."""
    _tokens_belo.pop(usuario_id, None)
    from backend.belo import olvidar_cliente  # tardío: evita el ciclo belo ↔ sesiones

    olvidar_cliente(usuario_id)


def sesiones_de(usuario_id: str) -> list[dict]:
    with almacen.conexion() as con:
        filas = con.execute("SELECT id, dispositivo, estado, creado_en, ultima_actividad, terminada_en, motivo "
                            "FROM sesiones WHERE usuario_id = ? ORDER BY ultima_actividad DESC LIMIT 20",
                            (usuario_id,)).fetchall()
    return [dict(f) for f in filas]


def purgar() -> int:
    """Las sesiones vigentes cuyo token de renovación venció (el dispositivo no se usó en
    SESION_DIAS_RENOVACION días) pasan a expirada: los vigías dejan de actuar con ellas."""
    with almacen.transaccion() as con:
        filas = con.execute("SELECT id, usuario_id FROM sesiones WHERE estado = 'vigente' AND renovacion_vence <= ?",
                            (almacen.ahora(),)).fetchall()
        con.executemany("UPDATE sesiones SET estado = 'expirada', terminada_en = ?, motivo = ? WHERE id = ?",
                        [(almacen.ahora(), "sin uso durante el período de renovación", f["id"]) for f in filas])
    for fila in filas:
        _evento(fila["usuario_id"], fila["id"], "sesion_expirada", "Tu sesión venció por falta de uso.")
    return len(filas)


# ---------------------------------------------------------------- delegación: actuar por la persona


def token_belo(usuario_id: str) -> str:
    """Token de acceso a Belo vigente para esa persona. Lo renueva con la delegación más reciente;
    si Belo la rechaza, la marca revocada y prueba con la siguiente. Sin ninguna → SinDelegacion."""
    guardado = _tokens_belo.get(usuario_id)
    if guardado and guardado[1] - MARGEN_TOKEN_BELO > time.time():
        return guardado[0]
    with _candado_de(usuario_id):
        guardado = _tokens_belo.get(usuario_id)          # otro hilo pudo renovarlo mientras esperaba
        if guardado and guardado[1] - MARGEN_TOKEN_BELO > time.time():
            return guardado[0]
        with almacen.conexion() as con:
            filas = con.execute("SELECT id, client_id, belo_refresh_cifrado FROM sesiones "
                                "WHERE usuario_id = ? AND estado = 'vigente' ORDER BY ultima_actividad DESC",
                                (usuario_id,)).fetchall()
        for fila in filas:
            try:
                respuesta = belo_oauth.renovar(llaves.descifrar(fila["belo_refresh_cifrado"]), fila["client_id"])
            except belo_oauth.DelegacionRechazada:
                with almacen.conexion() as con:
                    con.execute("UPDATE sesiones SET estado = 'revocada', terminada_en = ?, motivo = ? WHERE id = ?",
                                (almacen.ahora(), "Belo rechazó la delegación", fila["id"]))
                _evento(usuario_id, fila["id"], "sesion_revocada",
                        "Belo ya no acepta el acceso de esta sesión: vuelve a iniciar sesión.")
                continue
            actualizacion = [almacen.ahora()]
            consulta = "UPDATE sesiones SET belo_renovado_en = ?"
            if respuesta.get("refresh_token"):            # Belo rota la delegación: se guarda la nueva
                consulta += ", belo_refresh_cifrado = ?"
                actualizacion.append(llaves.cifrar(respuesta["refresh_token"]))
            with almacen.conexion() as con:
                con.execute(consulta + " WHERE id = ?", (*actualizacion, fila["id"]))
            vence = time.time() + float(respuesta.get("expires_in") or 300)
            _guardar_token_belo(usuario_id, respuesta["access_token"], vence)
            return respuesta["access_token"]
        _soltar_usuario(usuario_id)
        raise SinDelegacion("No hay una sesión vigente con Belo: vuelve a iniciar sesión")


def usuarios_para_vigias() -> list[str | None]:
    """A quién atienden los vigías: cada persona con al menos una sesión vigente. En modo demo, el
    usuario único (None: las rutas de siempre)."""
    if config.auth_modo() == "demo":
        return [None]
    with almacen.conexion() as con:
        filas = con.execute("SELECT DISTINCT usuario_id FROM sesiones WHERE estado = 'vigente'").fetchall()
    return [f["usuario_id"] for f in filas]
