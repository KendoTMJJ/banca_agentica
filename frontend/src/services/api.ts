import axios from "axios";

/** Único cliente HTTP. La URL sale de .env (VITE_API_URL); la API no usa cookies ni claves. */
const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL,
  timeout: 45000,   // una explicación redactada por IA puede tardar
});

export default api;
