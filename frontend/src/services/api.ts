import axios, { AxiosError } from "axios";

/** Si falta .env, se usa la URL del backend local (la misma de .env.example). */
const URL_POR_DEFECTO = "http://127.0.0.1:8000";

/** Único cliente HTTP. La URL sale de .env (VITE_API_URL); la API no usa cookies ni claves. */
const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || URL_POR_DEFECTO,
  timeout: 45000,   // una explicación redactada por IA puede tardar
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
