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

export default api;
