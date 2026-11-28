import type { VisualDecision } from "../../interfaces/explicacion/explicacion.interface";
import { formatearMonto } from "../../utils/formato";

const RESULTADO = {
  auto: "Salió sola: está dentro de tu mandato",
  requiere_aprobacion: "Pidió tu aprobación",
  bloqueada: "La bloqueó tu mandato",
  pendiente: "Todavía no la revisó el motor",
} as const;

interface Props {
  visual: VisualDecision;
  /** false cuando la frase del agente ya dice el porqué (evita leerlo dos veces). */
  conPorQue?: boolean;
}

/** ¿Por qué salió sola, pidió aprobación o se bloqueó? La regla contra el monto, lado a lado. */
const VisualDecisionRegla = ({ visual, conPorQue = true }: Props) => {
  const c = visual.comparacion;
  const tope = c ? Math.max(Number(c.monto), Number(c.limite)) * 1.08 || 1 : 1;
  const supera = c ? Number(c.monto) > Number(c.limite) : false;

  return (
    <figure className='decision'>
      <div className='decision__encabezado'>
        <span className='decision__resultado'>{RESULTADO[visual.resultado]}</span>
        {visual.regla && <span className='codigo'>{visual.regla}</span>}
      </div>
      {conPorQue && <p className='decision__por-que'>{visual.por_que}</p>}

      {c && (
        <div className='decision__medidor'>
          <div className='decision__pista' role='img'
               aria-label={`Este movimiento: ${formatearMonto(c.monto, c.moneda)}. Tu límite: ${formatearMonto(c.limite, c.moneda)}.`}>
            <span className={`decision__monto ${supera ? "decision__monto--supera" : ""}`}
                  style={{ width: `${(Number(c.monto) / tope) * 100}%` }} />
            <span className='decision__limite' style={{ left: `${(Number(c.limite) / tope) * 100}%` }} />
          </div>
          <div className='decision__cifras'>
            <span>
              Este movimiento <strong className='cifra'>{c.aproximado ? "≈ " : ""}{formatearMonto(c.monto, c.moneda)}</strong>
            </span>
            <span className='decision__cifra-limite'>
              Tu límite <strong className='cifra'>{formatearMonto(c.limite, c.moneda)}</strong>
            </span>
          </div>
          {supera && c.veces && <p className='decision__veces'>Lo supera {c.veces.replace(".", ",")} veces.</p>}
          {c.aproximado && <p className='campo__ayuda'>Convertido con la cotización de ahora: es aproximado.</p>}
        </div>
      )}
    </figure>
  );
};

export default VisualDecisionRegla;
