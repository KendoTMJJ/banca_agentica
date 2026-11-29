import axios, { AxiosError, type InternalAxiosRequestConfig } from "axios";
import { renovar, tokenAcceso } from "./auth/sesion";

/** Si falta .env, se usa la URL del backend local (la misma de .env.example). */
const URL_POR_DEFECTO = "http://127.0.0.1:8000";

/**
 * Único cliente HTTP. La URL sale de .env (VITE_API_URL). Sin cookies: cada pedido lleva el JWT de la
 * sesión de la app (Authorization: Bearer). En modo demo no hay sesión y la API no lo pide.
 */
const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || URL_POR_DEFECTO,
  timeout: 45000,   // una explicación redactada por IA puede tardar
});

api.interceptors.request.use((config) => {
  const token = tokenAcceso();
  if (token) config.headers.set("Authorization", `Bearer ${token}`);
  return config;
});

type ConReintento = InternalAxiosRequestConfig & { _renovado?: boolean };

/** Lleva a iniciar sesión recordando dónde estaba la persona (una sola vez, aunque fallen varios pedidos). */
let yendoAlLogin = false;
const irAlLogin = () => {
  if (yendoAlLogin || window.location.pathname.startsWith("/ingresar")) return;
  yendoAlLogin = true;
  const volver = `${window.location.pathname}${window.location.search}`;
  window.location.assign(`/ingresar?volver=${encodeURIComponent(volver)}`);
};

/**
 * 401: el JWT venció (dura minutos). Se renueva UNA vez y se reintenta el pedido; si la sesión ya
 * terminó (se cerró en otro lado, o Belo revocó el acceso), se vuelve a iniciar sesión.
 */
api.interceptors.response.use(undefined, async (error: AxiosError) => {
  const original = error.config as ConReintento | undefined;
  if (error.response?.status !== 401 || !original || original._renovado) return Promise.reject(error);
  original._renovado = true;
  const token = await renovar();
  if (!token) {
    irAlLogin();
    return Promise.reject(error);
  }
  original.headers.set("Authorization", `Bearer ${token}`);
  return api.request(original);
});

/**
 * La API siempre responde JSON. Si llega HTML (un proxy, el servidor de Vite o una URL mal
 * configurada devuelven index.html), se trata como error de conexión: antes ese texto llegaba
 * a las pantallas como si fueran datos y `.filter` sobre un string tiraba la app entera.
 */
api.interceptors.response.use((respuesta) => {
  const tipo = String(respuesta.headers["content-type"] ?? "");
  if (respuesta.status !== 204 && !tipo.includes("json")) {
    return Promise.reject(new AxiosError(
      "La respuesta no es de la API.",
      "ERR_NO_ES_API",
      respuesta.config,
      respuesta.request,
    ));
  }
  return respuesta;
});

// ─── Consultas compartidas ───────────────────────────────────────────────────────────────────
// Varias pantallas (la barra, el resumen, la bandeja) piden lo mismo cada pocos segundos. Dos GET
// iguales que salen juntos comparten una sola llamada, y una respuesta se reutiliza un instante.
// Cualquier POST/PUT/DELETE borra lo guardado: después de aprobar algo, todo se lee de nuevo.

const VIGENCIA_MS = 2000;
const enCurso = new Map<string, Promise<unknown>>();
const recientes = new Map<string, { hasta: number; respuesta: unknown }>();

api.interceptors.request.use((config) => {
  if ((config.method ?? "get").toLowerCase() !== "get") {
    recientes.clear();
  }
  return config;
});

const getOriginal = api.get.bind(api);

api.get = ((url: string, config?: Parameters<typeof getOriginal>[1]) => {
  const clave = `${url}?${JSON.stringify(config?.params ?? {})}`;
  const guardada = recientes.get(clave);
  if (guardada && guardada.hasta > Date.now()) return Promise.resolve(guardada.respuesta);
  const pendiente = enCurso.get(clave);
  if (pendiente) return pendiente;
  const pedido = getOriginal(url, config)
    .then((respuesta) => {
      recientes.set(clave, { hasta: Date.now() + VIGENCIA_MS, respuesta });
      return respuesta;
    })
    .finally(() => enCurso.delete(clave));
  enCurso.set(clave, pedido);
  return pedido;
}) as typeof api.get;

export default api;
