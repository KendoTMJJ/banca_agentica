import type { ResultadoEscenario, Simulacion } from "../../interfaces/inteligencia/inteligencia.interface";
import { formatearMonto, formatearMontoCorto } from "../../utils/formato";
import { nombreGasto } from "../../utils/mandato";

interface Props {
  simulacion: Simulacion | null;
  error: string | null;
  probando: boolean;
  /** El borrador cambió desde la última prueba. */
  desactualizada: boolean;
  alProbar: () => void;
}

const Icono = ({ ok }: { ok: boolean }) => (
  <svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='3'
       strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    {ok ? <path d='M5 12l5 5 9-10' /> : <><path d='M12 4l9 16H3z' /><path d='M12 10v4M12 17v.5' /></>}
  </svg>
);

/** Lo que cuenta cada tarjeta, armado solo con los campos del escenario. */
function leerEscenario(e: ResultadoEscenario): { ok: boolean; cifra: string; detalle: string } {
  const ok = e.alcanza && e.dia_sin_saldo == null;
  const cifra = e.dia_sin_saldo != null ? `El día ${e.dia_sin_saldo} no alcanza`
    : e.alcanza ? `Sobran ${formatearMonto(e.sobrante_usd, "USD")}`
    : `Te faltarían ${formatearMonto(e.sobrante_usd.replace("-", ""), "USD")}`;
  const detalle = e.supera_presupuesto ? "Pasas tu presupuesto del mes."
    : e.dia_sin_saldo != null ? "Los gastos llegan antes que el cobro."
    : !e.alcanza ? "No cubre impuestos, gastos fijos y tu colchón."
    : e.escenario === "normal" ? "Para repartir entre ahorro y tu cuenta."
    : "No pasas tu presupuesto.";
  return { ok, cifra, detalle };
}

/** "Así te iría con este mandato": POST /mandato/simular con el borrador, sin guardarlo. */
const SimulacionMandato = ({ simulacion, error, probando, desactualizada, alProbar }: Props) => {
  const normal = simulacion?.escenarios.find((e) => e.escenario === "normal") ?? simulacion?.escenarios[0];
  const base = !simulacion || !normal ? null
    : simulacion.base === "historial"
      // TODO: la simulación no dice cuántos meses de historial usó; cuando lo exponga, "los últimos N meses".
      ? `Lo probé con tus cobros de los últimos meses (en promedio, ${formatearMontoCorto(normal.ingresos_usd, "USD")} al mes).`
      : `Todavía no tengo tu historial: lo probé con un mes de referencia de ${formatearMontoCorto(normal.ingresos_usd, "USD")}.`;

  return (
    <section className='panel simulacion' aria-labelledby='titulo-simulacion' aria-live='polite' aria-busy={probando}>
      <div className='simulacion__cabecera'>
        <div className='simulacion__titulos'>
          <span className='chip-ia chip-ia--motor'>
            <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
                 strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
              <rect x='4' y='4' width='16' height='16' rx='3' /><path d='M9 12h6M12 9v6' />
            </svg>
            {simulacion?.fuente_explicacion === "plantilla"
              ? "Lo calcula el motor con tu historial"
              : "Lo calcula el motor con tu historial; lo explica la IA"}
          </span>
          <h2 id='titulo-simulacion' className='bloque-mandato__titulo'>Así te iría con estas reglas</h2>
          {base && <p className='simulacion__base'>{base}</p>}
        </div>
        <button type='button' className='boton boton--contorno boton--chico' disabled={probando} onClick={alProbar}>
          {probando ? "Probando…" : "Volver a probar"}
        </button>
      </div>

      {desactualizada && !probando && (
        <p className='campo-mandato__ayuda campo-mandato__ayuda--falta'>Cambiaste tus reglas: vuelve a probarlas para ver cómo te iría.</p>
      )}
      {error && <p className='aviso aviso--error'>{error}</p>}
      {!simulacion && !error && <p className='cargando'>Probando tus reglas con cuatro meses posibles…</p>}

      {simulacion && (
        <>
          <ul className='escenarios'>
            {simulacion.escenarios.map((e) => {
              const { ok, cifra, detalle } = leerEscenario(e);
              return (
                <li key={e.escenario} className={`escenario ${ok ? "escenario--ok" : "escenario--aviso"}`}>
                  <span className='escenario__titulo'><Icono ok={ok} />{e.titulo}</span>
                  <strong className='escenario__cifra cifra'>{cifra}</strong>
                  <span className='escenario__detalle'>{detalle}</span>
                  {e.gastos_que_piden_aprobacion.length > 0 && (
                    <span className='escenario__detalle'>
                      Te preguntaría por: {e.gastos_que_piden_aprobacion.map(nombreGasto).join(", ")}.
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
          {(simulacion.explicacion || simulacion.sugerencias.length > 0) && (
            <div className='simulacion__explicacion'>
              {simulacion.explicacion && <p className='simulacion__cita'>“{simulacion.explicacion}”</p>}
              {simulacion.sugerencias.length > 0 && (
                <>
                  <strong className='aprobar__rotulo'>Te sugiero</strong>
                  <ul className='reparto__lista'>{simulacion.sugerencias.map((s) => <li key={s}>{s}</li>)}</ul>
                </>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
};

export default SimulacionMandato;
