import type { VisualLineaTiempo } from "../../interfaces/explicacion/explicacion.interface";
import { formatearHora } from "../../utils/formato";

const QUIEN = {
  agente: "Agente",
  motor: "Motor",
  persona: "Tú",
  belo: "Belo",
  sistema: "Sistema",
} as const;

/** ¿Qué pasó y quién lo decidió? Cada paso con su responsable. */
const LineaTiempo = ({ visual }: { visual: VisualLineaTiempo }) => {
  if (!visual.pasos.length) return null;
  return (
    <ol className='linea'>
      {visual.pasos.map((p, i) => (
        <li key={`${p.fecha}-${i}`} className={`linea__paso linea__paso--${p.quien}`}>
          <span className='linea__quien'>{QUIEN[p.quien]}</span>
          <span className='linea__texto'>{p.texto}</span>
          <time className='linea__hora cifra' dateTime={p.fecha}>{formatearHora(p.fecha)}</time>
        </li>
      ))}
    </ol>
  );
};

export default LineaTiempo;
