import { useCallback, useEffect, useRef, useState } from "react";
import { getErrorMessage } from "../utils/getErrorMessage";

interface Consulta<T> {
  datos: T | null;
  error: string | null;
  cargando: boolean;
  recargar: () => Promise<void>;
}

/**
 * Pide datos a la API y, si se indica, los refresca cada `cadaMs` (la bandeja y la actividad
 * cambian solas cuando el agente avanza). Un error no borra lo que ya se mostraba.
 */
export function useConsulta<T>(pedir: () => Promise<T>, cadaMs?: number, mensajeError = "No se pudo cargar."): Consulta<T> {
  const [datos, setDatos] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(true);
  const pedirRef = useRef(pedir);

  useEffect(() => {
    pedirRef.current = pedir;
  }, [pedir]);

  const recargar = useCallback(async () => {
    try {
      setDatos(await pedirRef.current());
      setError(null);
    } catch (err) {
      setError(getErrorMessage(err, mensajeError));
    } finally {
      setCargando(false);
    }
  }, [mensajeError]);

  useEffect(() => {
    void recargar();
    if (!cadaMs) return;
    // Con la pestaña en segundo plano no se consulta; al volver, se refresca enseguida.
    const id = window.setInterval(() => {
      if (!document.hidden) void recargar();
    }, cadaMs);
    const alVolver = () => {
      if (!document.hidden) void recargar();
    };
    document.addEventListener("visibilitychange", alVolver);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", alVolver);
    };
  }, [recargar, cadaMs]);

  return { datos, error, cargando, recargar };
}
