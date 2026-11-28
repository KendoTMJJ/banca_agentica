import type { VisualReparto } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion, TipoOperacion } from "../../interfaces/operacion/operacion.interface";
import { formatearMontoCorto, formatearPorcentaje, nombreDestino } from "../../utils/formato";

/** Color de cada caja según a dónde fue el dinero (resumen.dc.html). */
const TONO: Record<TipoOperacion, string> = {
  separar_impuestos: "espera",
  ahorro_rendimiento: "hecho",
  conversion: "blanco",
  pago: "blanco",
  congelar_tarjeta: "alerta",
};

interface Props {
  visual: VisualReparto;
  /** Pagos del mismo cobro (no vienen en las partes del reparto). */
  pagos?: Operacion[];
  /** Lo que sobró según la propuesta de reparto vigente: caja verde punteada "Sobra · Tú decides". */
  sobrante?: { monto: string; moneda: string } | null;
  /** Para el rótulo "IMPUESTOS 20%", del mandato. */
  porcentajeImpuestos?: string | null;
}

interface Destino {
  clave: string;
  rotulo: string;
  monto: string;
  moneda: string;
  tono: string;
  punteado?: boolean;
}

// Medidas de la maqueta: cajas de 56px separadas 90px, círculo de radio 58 a la izquierda.
const PASO = 90;
const MARGEN = 17;
const CAJA_ALTO = 56;
const CAJA_X = 296;
const CAJA_ANCHO = 152;
const ANCHO = CAJA_X + CAJA_ANCHO + 12;
const CIRCULO_X = 78;
const SALIDA_X = 136;
const LLEGADA_X = CAJA_X - 4;

/** Lo que entra en una caja de 152px: hasta 16 letras. */
function recortar(texto: string, maximo = 16): string {
  return texto.length > maximo ? `${texto.slice(0, maximo - 1).trimEnd()}…` : texto;
}

function rotulo(tipo: TipoOperacion, etiqueta: string, porcentajeImpuestos?: string | null): string {
  if (tipo === "separar_impuestos" && porcentajeImpuestos) return `Impuestos ${formatearPorcentaje(porcentajeImpuestos)}`;
  if (tipo === "conversion") return "A pesos";
  return etiqueta;
}

/**
 * ¿A dónde fue el cobro? Un círculo con el monto y una línea neón hacia una caja por destino.
 * Cuántas cajas hay, dónde van y qué dicen sale de las partes, los pagos y la propuesta de reparto.
 */
const VisualRepartoBar = ({ visual, pagos = [], sobrante = null, porcentajeImpuestos = null }: Props) => {
  const destinos: Destino[] = [
    ...visual.partes.map((p) => ({
      clave: p.operacion_id, rotulo: rotulo(p.tipo, p.etiqueta, porcentajeImpuestos),
      monto: p.monto, moneda: p.moneda, tono: TONO[p.tipo] ?? "blanco",
    })),
    ...pagos.map((op) => ({
      clave: op.id, rotulo: recortar(nombreDestino(op.destino)), monto: op.monto, moneda: op.moneda, tono: "blanco",
    })),
    // Con propuesta de reparto, lo que queda es el sobrante que decide la persona; si no, lo que quedó disponible.
    sobrante
      ? { clave: "sobrante", rotulo: "Sobra · Tú decides", monto: sobrante.monto, moneda: sobrante.moneda, tono: "hecho", punteado: true }
      : { clave: "resto", rotulo: "Disponible", monto: visual.resto, moneda: visual.moneda, tono: "resto" },
  ].filter((d) => Number(d.monto) > 0);

  const n = Math.max(destinos.length, 1);
  const altoCajas = 2 * MARGEN + (n - 1) * PASO + CAJA_ALTO;
  const alto = Math.max(altoCajas, 150);
  const centroY = alto / 2;
  const total = formatearMontoCorto(visual.total, visual.moneda).replace(`${visual.moneda} `, "");

  return (
    <svg className='neon' role='img' viewBox={`0 0 ${ANCHO} ${alto}`} width={ANCHO} height={alto} fill='none'
         aria-label={`Los ${formatearMontoCorto(visual.total, visual.moneda)} se reparten en: ${
           destinos.map((d) => `${d.rotulo}, ${formatearMontoCorto(d.monto, d.moneda)}`).join("; ")}`}>
      <circle className='neon__anillo' cx={CIRCULO_X} cy={centroY} r='58' strokeWidth='3' />
      <circle className='neon__anillo' cx={CIRCULO_X} cy={centroY} r='44' strokeWidth='1.5' strokeDasharray='4 6' />
      <text className='neon__moneda' x={CIRCULO_X} y={centroY - 5} textAnchor='middle'>{visual.moneda}</text>
      <text className={`neon__total ${total.length > 6 ? "neon__total--largo" : ""}`} x={CIRCULO_X} y={centroY + 19}
            textAnchor='middle'>{total}</text>

      {destinos.map((d, i) => {
        const cajaY = MARGEN + i * PASO + (alto - altoCajas) / 2;
        const llegadaY = cajaY + CAJA_ALTO / 2;
        const salidaY = centroY + (i - (n - 1) / 2) * 9;
        const punteado = d.punteado ? "7 7" : undefined;
        return (
          <g key={d.clave}>
            <path className='neon__linea' strokeWidth='3' strokeLinecap='round' strokeDasharray={punteado}
                  d={`M${SALIDA_X} ${salidaY} C 210 ${salidaY}, 220 ${llegadaY}, ${LLEGADA_X} ${llegadaY}`} />
            <rect className={`neon__caja neon__caja--${d.tono}`} x={CAJA_X} y={cajaY} width={CAJA_ANCHO}
                  height={CAJA_ALTO} rx='16' strokeWidth='3' strokeDasharray={punteado} />
            <text className={`neon__rotulo neon__rotulo--${d.tono} ${d.rotulo.length > 12 ? "neon__rotulo--largo" : ""}`}
                  x={CAJA_X + CAJA_ANCHO / 2} y={cajaY + 24}
                  textAnchor='middle'>{d.rotulo.toLocaleUpperCase("es")}</text>
            <text className='neon__monto' x={CAJA_X + CAJA_ANCHO / 2} y={cajaY + 44} textAnchor='middle'>
              {formatearMontoCorto(d.monto, d.moneda)}
            </text>
          </g>
        );
      })}
    </svg>
  );
};

export default VisualRepartoBar;
