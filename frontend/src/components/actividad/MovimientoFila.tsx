import { TIPOS } from "../../constants/estados";
import type { VisualDecision, VisualLineaTiempo, VisualRango } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import { formatearMonto, nombreDestino } from "../../utils/formato";
import EstadoBadge from "../shared/EstadoBadge";
import LineaTiempo from "../explicacion/LineaTiempo";
import VisualDecisionRegla from "../explicacion/VisualDecisionRegla";
import VisualRangoAhorro from "../explicacion/VisualRangoAhorro";

interface Props {
  op: Operacion;
  frase?: string;
  decision?: VisualDecision;
  rango?: VisualRango;
  linea?: VisualLineaTiempo;
}

/** Cada movimiento con su monto en cifras y, debajo, su porqué en la voz del agente. */
const MovimientoFila = ({ op, frase, decision, rango, linea }: Props) => {
  const hayDetalle = Boolean(decision || rango || linea?.pasos.length);
  return (
    <article className='movimiento'>
      <div className='movimiento__cabecera'>
        <div className='movimiento__que'>
          <span className='movimiento__tipo'>{TIPOS[op.tipo] ?? op.tipo}</span>
          <span className='movimiento__destino'>{nombreDestino(op.destino)}</span>
        </div>
        <span className='movimiento__monto cifra'>{formatearMonto(op.monto, op.moneda)}</span>
        <EstadoBadge estado={op.estado} />
      </div>
      <p className='voz voz--chica movimiento__porque'>{frase ?? op.motivo}</p>
      {hayDetalle && (
        <details className='movimiento__detalle'>
          <summary>Ver por qué y quién decidió</summary>
          <div className='movimiento__visuales'>
            {decision && <VisualDecisionRegla visual={decision} />}
            {rango && <VisualRangoAhorro visual={rango} />}
            {linea && <LineaTiempo visual={linea} />}
          </div>
        </details>
      )}
    </article>
  );
};

export default MovimientoFila;
