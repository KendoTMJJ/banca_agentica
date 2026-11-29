import { useSyncExternalStore, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useConsulta } from "../../hooks/useConsulta";
import { haySesion, suscribir } from "../../services/auth/sesion";
import { cuentaService } from "../../services/cuenta.service";

/**
 * Las pantallas de la persona exigen sesión cuando el backend pide login (auth_modo "belo").
 * En modo demo (simulador) pasa directo. Si el servidor no responde, deja pasar: cada pantalla ya
 * muestra su propio "sin conexión", y la API igual rechaza lo que no tenga sesión.
 */
const RequiereSesion = ({ children }: { children: ReactNode }) => {
  const salud = useConsulta(cuentaService.salud);
  const conSesion = useSyncExternalStore(suscribir, haySesion);
  const ubicacion = useLocation();

  if (salud.cargando && !salud.datos) return null;
  if (salud.datos?.auth_modo === "belo" && !conSesion) {
    const volver = encodeURIComponent(`${ubicacion.pathname}${ubicacion.search}`);
    return <Navigate to={`/ingresar?volver=${volver}`} replace />;
  }
  return <>{children}</>;
};

export default RequiereSesion;
