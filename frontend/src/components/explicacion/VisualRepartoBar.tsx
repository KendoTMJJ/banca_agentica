import type { VisualReparto } from "../../interfaces/explicacion/explicacion.interface";
import { formatearMonto } from "../../utils/formato";

/** ¿A dónde fue el cobro? Una barra con cada parte del ingreso y lo que queda disponible. */
const VisualRepartoBar = ({ visual }: { visual: VisualReparto }) => {
  const total = Number(visual.total) || 1;
  const segmentos = [
    ...visual.partes.map((p, i) => ({ clave: p.operacion_id, etiqueta: p.etiqueta, monto: p.monto, clase: `reparto__parte--${i % 3}` })),
    { clave: "resto", etiqueta: "Queda disponible", monto: visual.resto, clase: "reparto__parte--resto" },
  ].filter((s) => Number(s.monto) > 0);

  return (
    <figure className='reparto'>
      <div className='reparto__barra' role='img'
           aria-label={segmentos.map((s) => `${s.etiqueta}: ${formatearMonto(s.monto, visual.moneda)}`).join(", ")}>
        {segmentos.map((s) => (
          <span key={s.clave} className={`reparto__parte ${s.clase}`} style={{ flexGrow: Number(s.monto) / total }} />
        ))}
      </div>
      <figcaption className='reparto__leyenda'>
        {segmentos.map((s) => (
          <span key={s.clave} className='reparto__item'>
            <span className={`reparto__muestra ${s.clase}`} aria-hidden='true' />
            <span className='reparto__nombre'>{s.etiqueta}</span>
            <span className='cifra reparto__monto'>{formatearMonto(s.monto, visual.moneda)}</span>
          </span>
        ))}
      </figcaption>
    </figure>
  );
};

export default VisualRepartoBar;
