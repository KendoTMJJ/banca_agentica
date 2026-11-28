import { isAxiosError } from "axios";

/** La API (FastAPI) responde los errores como {"detail": "..."} o {"detail": [{msg}, …]} (validación). */
export function getErrorMessage(err: unknown, fallback: string): string {
  if (isAxiosError(err)) {
    if (err.code === "ERR_NO_ES_API") return "No se encontró la API. Revisa VITE_API_URL en el archivo .env del frontend.";
    if (!err.response) return "No hay conexión con el servidor. Revisa que el backend esté corriendo.";
    const detail = (err.response.data as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const mensajes = detail
        .map((d) => (typeof d === "object" && d && "msg" in d ? String((d as { msg: unknown }).msg) : ""))
        .map((m) => m.replace(/^Value error, /, ""))   // prefijo técnico de la validación del backend
        .filter(Boolean);
      if (mensajes.length) return mensajes.join(" ");
    }
  }
  return fallback;
}
