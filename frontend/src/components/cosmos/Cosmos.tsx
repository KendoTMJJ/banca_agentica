import { useEffect, useRef } from "react";
import { useLocation } from "react-router-dom";
import urlTierra from "../../assets/tierra.webp";
import { estadoDeRuta } from "./estados";
import { crearCosmos, type Cosmos as MotorCosmos } from "./motor";

/**
 * El fondo de la app: la Tierra en WebGL, compartida por todas las pestañas.
 *
 * Capas (de atrás hacia adelante):
 *   1. .cosmos__fondo   ambiente espacial en CSS (también es el respaldo sin WebGL)
 *   2–3. el lienzo      estrellas, planeta, atmósfera, órbitas y destello (shader.ts)
 *   4. .cosmos__velo    oscurece apenas donde va el contenido, para que siempre se lea
 * Encima van el contenido y los controles (RootLayout). Nada de esto recibe clics ni foco.
 *
 * Al cambiar de pestaña, el planeta pasa al estado de esa ruta (estados.ts) con una transición.
 */
const Cosmos = () => {
  const contenedor = useRef<HTMLDivElement>(null);
  const motor = useRef<MotorCosmos | null>(null);
  const { pathname } = useLocation();

  useEffect(() => {
    const caja = contenedor.current;
    if (!caja) return;
    // El lienzo se crea aquí (y no en JSX) para que cada montaje tenga su propio contexto WebGL:
    // en StrictMode el efecto corre dos veces y un contexto ya liberado no se puede reusar.
    const lienzo = document.createElement("canvas");
    lienzo.className = "cosmos__lienzo";
    caja.appendChild(lienzo);
    const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const m = crearCosmos(lienzo, urlTierra, {
      reducido,
      alListo: () => { caja.dataset.estado = "listo"; },
    });
    if (!m) {
      caja.dataset.estado = "sin-webgl";
      lienzo.remove();
      return;
    }
    const perdido = () => { caja.dataset.estado = "sin-webgl"; };
    lienzo.addEventListener("webglcontextlost", perdido);
    motor.current = m;
    return () => {
      lienzo.removeEventListener("webglcontextlost", perdido);
      m.destruir();
      lienzo.remove();
      motor.current = null;
      delete caja.dataset.estado;
    };
  }, []);

  useEffect(() => {
    motor.current?.fijar(estadoDeRuta(pathname));
  }, [pathname]);

  return (
    <div ref={contenedor} className='cosmos' aria-hidden='true'>
      <div className='cosmos__fondo' />
      <div className='cosmos__velo' />
    </div>
  );
};

export default Cosmos;
