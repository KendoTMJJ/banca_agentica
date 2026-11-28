import { ESTADOS } from "../../constants/estados";
import type { EstadoOperacion } from "../../interfaces/operacion/operacion.interface";

const CLASE_POR_TONO = {
  neutro: "",
  hecho: "insignia--hecho",
  espera: "insignia--espera",
  proceso: "insignia--proceso",
  alerta: "insignia--alerta",
} as const;

const EstadoBadge = ({ estado }: { estado: EstadoOperacion }) => {
  const info = ESTADOS[estado] ?? { texto: estado, icono: "○", tono: "neutro" as const };
  return (
    <span className={`insignia ${CLASE_POR_TONO[info.tono]}`}>
      <span className='insignia__icono' aria-hidden='true'>{info.icono}</span>
      {info.texto}
    </span>
  );
};

export default EstadoBadge;
