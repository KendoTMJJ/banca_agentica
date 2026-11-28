import type { ReactNode } from "react";
import { ESTADOS, type IconoEstado, type Tono } from "../../constants/estados";
import type { EstadoOperacion } from "../../interfaces/operacion/operacion.interface";

/**
 * Trazos de actividad.dc.html (16px, viewBox 24). "alerta" y "menos" no están en la maqueta:
 * siguen el mismo estilo de trazo para fallida y rechazada.
 */
const TRAZOS: Record<IconoEstado, { grosor: string; dibujo: ReactNode }> = {
  check: { grosor: "3", dibujo: <path d='M5 12l5 5 9-10' /> },
  pausa: { grosor: "3", dibujo: <path d='M8 5v14M16 5v14' /> },
  flechas: { grosor: "2.6", dibujo: <path d='M20 12a8 8 0 1 1-3-6.2M20 4v5h-5' /> },
  reloj: { grosor: "2.6", dibujo: <><circle cx='12' cy='12' r='9' /><path d='M12 7v5l3 2' /></> },
  abajo: { grosor: "3", dibujo: <path d='M12 5v10M7 11l5 5 5-5M5 20h14' /> },
  x: { grosor: "3", dibujo: <path d='M6 6l12 12M18 6L6 18' /> },
  alerta: { grosor: "2.6", dibujo: <><circle cx='12' cy='12' r='9' /><path d='M12 7v6M12 16.5v.5' /></> },
  menos: { grosor: "3", dibujo: <path d='M6 12h12' /> },
  circulo: { grosor: "2.6", dibujo: <circle cx='12' cy='12' r='7' strokeDasharray='3 4' /> },
};

const CLASE_POR_TONO: Record<Tono, string> = {
  neutro: "estado--neutro",
  hecho: "estado--hecho",
  espera: "estado--espera",
  proceso: "estado--proceso",
  alerta: "estado--alerta",
};

export const IconoDeEstado = ({ icono }: { icono: IconoEstado }) => {
  const trazo = TRAZOS[icono];
  return (
    <svg className='estado__icono' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor'
         strokeWidth={trazo.grosor} aria-hidden='true'>
      {trazo.dibujo}
    </svg>
  );
};

/** Ícono de trazo + texto en el color del tono, sin fondo (DISENO.md · EstadoBadge). */
const EstadoBadge = ({ estado }: { estado: EstadoOperacion }) => {
  const info = ESTADOS[estado] ?? { texto: estado, icono: "circulo" as const, tono: "neutro" as const };
  return (
    <span className={`estado ${CLASE_POR_TONO[info.tono]}`}>
      <IconoDeEstado icono={info.icono} />
      {info.texto}
    </span>
  );
};

export default EstadoBadge;
