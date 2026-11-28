import type { VisualRango } from "../../interfaces/explicacion/explicacion.interface";
import { formatearPorcentaje } from "../../utils/formato";

/** ¿Por qué ahorró ese porcentaje? El elegido, dentro del rango que fijó la persona. */
const VisualRangoAhorro = ({ visual }: { visual: VisualRango }) => {
  const min = Number(visual.minimo);
  const max = Number(visual.maximo);
  const elegido = Number(visual.elegido);
  const desde = 0;
  const hasta = Math.max(max * 1.25, elegido, 1);
  const pos = (v: number) => `${((v - desde) / (hasta - desde)) * 100}%`;

  return (
    <figure className='rango'>
      <div className='rango__pista' role='img'
           aria-label={`Ahorro elegido ${formatearPorcentaje(elegido)}, dentro de tu rango de ${formatearPorcentaje(min)} a ${formatearPorcentaje(max)}.`}>
        <span className='rango__permitido' style={{ left: pos(min), width: `calc(${pos(max)} - ${pos(min)})` }} />
        <span className='rango__elegido' style={{ left: pos(elegido) }} />
      </div>
      <div className='rango__marcas cifra'>
        <span style={{ left: pos(min) }}>{formatearPorcentaje(min)}</span>
        <span style={{ left: pos(max) }}>{formatearPorcentaje(max)}</span>
      </div>
      <figcaption className='rango__texto'>
        Ahorro elegido: <strong className='cifra'>{formatearPorcentaje(elegido)}</strong>
      </figcaption>
    </figure>
  );
};

export default VisualRangoAhorro;
