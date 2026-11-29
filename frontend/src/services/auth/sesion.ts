/**
 * La sesión de la app (no la de Belo): los tokens que emite el backend en POST /sesion.
 *
 * - Acceso (JWT corto): en memoria y en sessionStorage (sobrevive a recargar la pestaña).
 * - Renovación: en localStorage (sobrevive a cerrar el navegador). El backend lo rota en cada uso.
 * - dispositivo_id: fijo por navegador; una sesión por dispositivo (cerrar aquí no cierra el celular).
 *
 * Usa fetch y no el cliente axios: así renovar nunca entra en el interceptor que renueva.
 */
import type { TokensBelo } from "./belo-oauth";
import { aleatorio } from "./pkce";

const URL_API = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
const CLAVE_ACCESO = "sesion_acceso";
const CLAVE_RENOVACION = "sesion_renovacion";
const CLAVE_DISPOSITIVO = "dispositivo_id";
const CLAVE_PERSONA = "sesion_persona";

export interface SesionEmitida {
  token_acceso: string;
  token_renovacion: string;
  expira_en: number;
  usuario_id: string;
  email: string | null;
}

export interface Persona { usuario_id: string; email: string | null }

let acceso: string | null = sessionStorage.getItem(CLAVE_ACCESO);
let renovando: Promise<string | null> | null = null;
const oyentes = new Set<() => void>();

const avisar = () => oyentes.forEach((oyente) => oyente());

/** Para que la barra (y lo que haga falta) se entere de iniciar o cerrar sesión. */
export const suscribir = (oyente: () => void): (() => void) => {
  oyentes.add(oyente);
  return () => oyentes.delete(oyente);
};

export const dispositivoId = (): string => {
  let id = localStorage.getItem(CLAVE_DISPOSITIVO);
  if (!id) {
    id = aleatorio(18).replace(/[^A-Za-z0-9_-]/g, "");
    localStorage.setItem(CLAVE_DISPOSITIVO, id);
  }
  return id;
};

/** Un nombre corto para reconocer el dispositivo en la lista de sesiones (nunca para autorizar). */
const nombreDispositivo = (): string => {
  const ua = navigator.userAgent;
  const navegador = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox"
    : /Safari\//.test(ua) ? "Safari" : "Navegador";
  const sistema = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Windows/.test(ua) ? "Windows"
    : /Mac OS/.test(ua) ? "macOS" : /Linux/.test(ua) ? "Linux" : "";
  return sistema ? `${navegador} en ${sistema}` : navegador;
};

const guardar = (emitida: SesionEmitida) => {
  acceso = emitida.token_acceso;
  sessionStorage.setItem(CLAVE_ACCESO, emitida.token_acceso);
  localStorage.setItem(CLAVE_RENOVACION, emitida.token_renovacion);
  localStorage.setItem(CLAVE_PERSONA, JSON.stringify({ usuario_id: emitida.usuario_id, email: emitida.email }));
  avisar();
};

/** Olvida la sesión en este navegador (sin avisar al backend: para eso, cerrarSesion). */
export const limpiar = () => {
  acceso = null;
  sessionStorage.removeItem(CLAVE_ACCESO);
  localStorage.removeItem(CLAVE_RENOVACION);
  localStorage.removeItem(CLAVE_PERSONA);
  avisar();
};

export const tokenAcceso = (): string | null => acceso;

export const haySesion = (): boolean => Boolean(acceso || localStorage.getItem(CLAVE_RENOVACION));

export const persona = (): Persona | null => {
  const crudo = localStorage.getItem(CLAVE_PERSONA);
  return crudo ? JSON.parse(crudo) as Persona : null;
};

const llamar = async (ruta: string, init: RequestInit): Promise<Response> =>
  fetch(`${URL_API}${ruta}`, { ...init, headers: { "Content-Type": "application/json", ...init.headers } });

/** Termina el login: le entrega al backend los tokens de Belo (que el navegador descarta enseguida). */
export const abrirSesion = async (belo: TokensBelo, clientId: string): Promise<void> => {
  const respuesta = await llamar("/sesion", {
    method: "POST",
    body: JSON.stringify({
      belo_access_token: belo.access_token,
      belo_refresh_token: belo.refresh_token,
      client_id: clientId,
      dispositivo_id: dispositivoId(),
      dispositivo: nombreDispositivo(),
    }),
  });
  if (!respuesta.ok) {
    throw new Error(respuesta.status === 503 ? "Belo no responde. Inténtalo en unos segundos."
      : "No se pudo abrir tu sesión. Vuelve a intentarlo.");
  }
  guardar(await respuesta.json() as SesionEmitida);
};

/**
 * JWT nuevo con el token de renovación. Un solo vuelo: si diez pedidos reciben 401 a la vez, se
 * renueva una vez y todos esperan ese resultado. Devuelve el token nuevo, o null si la sesión terminó.
 */
export const renovar = (): Promise<string | null> => {
  if (renovando) return renovando;
  const tokenRenovacion = localStorage.getItem(CLAVE_RENOVACION);
  if (!tokenRenovacion) return Promise.resolve(null);
  renovando = (async () => {
    try {
      const respuesta = await llamar("/sesion/renovar", {
        method: "POST", body: JSON.stringify({ token_renovacion: tokenRenovacion }),
      });
      if (respuesta.status === 401) {
        limpiar();
        return null;
      }
      if (!respuesta.ok) return null;          // el servidor falló: no se cierra la sesión por eso
      const emitida = await respuesta.json() as SesionEmitida;
      guardar(emitida);
      return emitida.token_acceso;
    } catch {
      return null;                             // sin red: se reintenta en el próximo pedido
    } finally {
      renovando = null;
    }
  })();
  return renovando;
};

/** Cierra la sesión en el backend (en este dispositivo o en todos) y la olvida aquí. */
export const cerrarSesion = async (todas = false): Promise<void> => {
  const token = acceso ?? await renovar();
  if (token) {
    await llamar(`/sesion${todas ? "?todas=true" : ""}`, {
      method: "DELETE", headers: { Authorization: `Bearer ${token}` },
    }).catch(() => undefined);                 // aunque falle la red, aquí se cierra igual
  }
  limpiar();
};
