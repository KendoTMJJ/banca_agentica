import type { TipoOperacion } from "../../interfaces/operacion/operacion.interface";
import type { VisualReparto } from "../../interfaces/explicacion/explicacion.interface";
import { formatearMontoCorto } from "../../utils/formato";

/** Color de cada caja según a dónde fue el dinero (resumen.dc.html). */
const TONO: Record<TipoOperacion, string> = {
  separar_impuestos: "espera",
  ahorro_rendimiento: "hecho",
  conversion: "pesos",
  pago: "pago",
  congelar_tarjeta: "alerta",
};

// Medidas de la maqueta: cajas de 56px separadas 107px, círculo de radio 58 a la izquierda.
const PASO = 107;
const MARGEN = 30;
const CAJA_ALTO = 56;
const CAJA_X = 300;
const CAJA_ANCHO = 140;
const ANCHO = CAJA_X + CAJA_ANCHO + 12;
const CIRCULO_X = 78;
const SALIDA_X = 136;
const LLEGADA_X = CAJA_X - 4;

/**
 * ¿A dónde fue el cobro? Un círculo con el monto y una línea neón hacia una caja por destino.
 * Cuántas cajas hay, dónde van y qué dicen sale de las partes del reparto, nada es fijo.
 */
const VisualRepartoBar = ({ visual }: { visual: VisualReparto }) => {
  const destinos = [
    ...visual.partes.map((p) => ({ clave: p.operacion_id, etiqueta: p.etiqueta, monto: p.monto, tono: TONO[p.tipo] ?? "pago" })),
    { clave: "resto", etiqueta: "Disponible", monto: visual.resto, tono: "resto" },
  ].filter((d) => Number(d.monto) > 0);

  const n = Math.max(destinos.length, 1);
  const alto = Math.max(2 * MARGEN + (n - 1) * PASO + CAJA_ALTO, 150);
  const centroY = alto / 2;
  const total = formatearMontoCorto(visual.total, visual.moneda).replace(`${visual.moneda} `, "");

  return (
    <svg className='neon' role='img' viewBox={`0 0 ${ANCHO} ${alto}`} width={ANCHO} height={alto} fill='none'
         aria-label={`Los ${formatearMontoCorto(visual.total, visual.moneda)} se reparten en: ${
           destinos.map((d) => `${d.etiqueta}, ${formatearMontoCorto(d.monto, visual.moneda)}`).join("; ")}`}>
      <circle className='neon__anillo' cx={CIRCULO_X} cy={centroY} r='58' strokeWidth='3' />
      <circle className='neon__anillo' cx={CIRCULO_X} cy={centroY} r='44' strokeWidth='1.5' strokeDasharray='4 6' />
      <text className='neon__moneda' x={CIRCULO_X} y={centroY - 5} textAnchor='middle'>{visual.moneda}</text>
      <text className={`neon__total ${total.length > 6 ? "neon__total--largo" : ""}`} x={CIRCULO_X} y={centroY + 19}
            textAnchor='middle'>{total}</text>

      {destinos.map((d, i) => {
        const cajaY = MARGEN + i * PASO + (alto - (2 * MARGEN + (n - 1) * PASO + CAJA_ALTO)) / 2;
        const llegadaY = cajaY + CAJA_ALTO / 2;
        const salidaY = centroY + (i - (n - 1) / 2) * 15;
        return (
          <g key={d.clave}>
            <path className='neon__linea' strokeWidth='3' strokeLinecap='round'
                  d={`M${SALIDA_X} ${salidaY} C 210 ${salidaY}, 220 ${llegadaY}, ${LLEGADA_X} ${llegadaY}`} />
            <rect className={`neon__caja neon__caja--${d.tono}`} x={CAJA_X} y={cajaY} width={CAJA_ANCHO}
                  height={CAJA_ALTO} rx='16' strokeWidth='3' />
            <text className={`neon__rotulo neon__rotulo--${d.tono}`} x={CAJA_X + CAJA_ANCHO / 2} y={cajaY + 24}
                  textAnchor='middle'>{d.etiqueta.toLocaleUpperCase("es")}</text>
            <text className='neon__monto' x={CAJA_X + CAJA_ANCHO / 2} y={cajaY + 44} textAnchor='middle'>
              {formatearMontoCorto(d.monto, visual.moneda)}
            </text>
          </g>
        );
      })}
    </svg>
  );
};

export default VisualRepartoBar;
