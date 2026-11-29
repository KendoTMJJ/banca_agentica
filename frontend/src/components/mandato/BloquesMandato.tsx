import { useState } from "react";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import type { GastoFijo, MontoConMoneda, Reglas, TipoDestino } from "../../interfaces/reglas/reglas.interface";
import { formatearMonto, formatearPorcentaje } from "../../utils/formato";
import { alcanciasRepetidas, enPalabras } from "../../utils/mandato";
import { ElegirMoneda, TarjetaGasto, TarjetaLimite, TarjetaPorcentaje } from "./TarjetasMandato";

/**
 * Bloques del mandato (mandato.dc.html). Son los mismos en /mandato y en el onboarding
 * (/bienvenida): cada uno edita una parte del borrador con `cambiar`.
 */

export type Cambiar = (cambio: (r: Reglas) => void) => void;


const Check = () => (
  <svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='3'
       strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    <path d='M5 12l5 5 9-10' />
  </svg>
);

// ─── Campos ──────────────────────────────────────────────────────────────────────────────────

/** Tarjetas seleccionables con las alcancías de belo (un grupo de radios). */
const ElegirAlcancia = ({ nombre, leyenda, valor, alcancias, alCambiar }: {
  nombre: string; leyenda: string; valor: string; alcancias: Alcancia[]; alCambiar: (id: string) => void;
}) => (
  <fieldset className='alcancias'>
    <legend className='campo-mandato__etiqueta alcancias__leyenda'>{leyenda}</legend>
    <div className='alcancias__opciones'>
      {alcancias.map((a) => {
        const elegida = a.id === valor;
        const rinde = a.rendimiento ? ` · rinde ${formatearPorcentaje(a.rendimiento.replace("%", ""))} anual` : "";
        return (
          <label key={a.id} className={`alcancia ${elegida ? "alcancia--elegida" : ""}`}>
            <input type='radio' name={nombre} value={a.id} checked={elegida} className='alcancia__radio'
                   onChange={() => alCambiar(a.id)} />
            {elegida ? <span className='alcancia__marca'><Check /></span> : <span className='alcancia__circulo' aria-hidden='true' />}
            <span className='alcancia__texto'>
              <strong>{a.nombre ?? `Alcancía ${a.id}`}</strong>
              <span className='alcancia__saldo cifra'>
                {a.saldo != null && a.moneda ? formatearMonto(a.saldo, a.moneda) : "Sin saldo leído"}{rinde}
              </span>
            </span>
          </label>
        );
      })}
    </div>
  </fieldset>
);

// ─── Cada cobro ──────────────────────────────────────────────────────────────────────────────

export const BloqueCobro = ({ reglas, cambiar, alcancias, errorAlcancias }: {
  reglas: Reglas; cambiar: Cambiar; alcancias: Alcancia[] | null; errorAlcancias: string | null;
}) => {
  const r = reglas;
  const hayAlcancias = Boolean(alcancias && alcancias.length > 0);
  const [impuestosAbierto, setImpuestosAbierto] = useState(false);
  return (
    <section className='panel bloque-mandato' aria-labelledby='bloque-cobro'>
      <h2 id='bloque-cobro' className='bloque-mandato__titulo'>Cada cobro</h2>

      <TarjetaPorcentaje id='mandato-impuestos' titulo='Para impuestos' significado='Siempre exacto. La IA nunca decide este número.'
                         valor={r.ingresos.porcentaje_impuestos} abierto={impuestosAbierto}
                         alAlternar={() => setImpuestosAbierto((v) => !v)}
                         alCambiar={(v) => cambiar((x) => { x.ingresos.porcentaje_impuestos = v; })} />

      {hayAlcancias ? (
        <>
          <ElegirAlcancia nombre='alcancia-impuestos' leyenda='¿En qué alcancía de belo van los impuestos?'
                          valor={r.ingresos.alcancia_impuestos} alcancias={alcancias!}
                          alCambiar={(id) => cambiar((x) => { x.ingresos.alcancia_impuestos = id; })} />
          <div className='campo-mandato'>
            <ElegirAlcancia nombre='alcancia-ahorro' leyenda='¿Y en cuál guardas tu ahorro?'
                            valor={r.ingresos.alcancia_ahorro} alcancias={alcancias!}
                            alCambiar={(id) => cambiar((x) => { x.ingresos.alcancia_ahorro = id; })} />
            <span className={`campo-mandato__ayuda ${alcanciasRepetidas(r) ? "campo-mandato__ayuda--falta" : ""}`} role='status'>
              {alcanciasRepetidas(r) ? "Elige dos alcancías distintas: una para impuestos y otra para el ahorro. "
                : "Tienen que ser distintas. "}
              El ahorro no es un % fijo: cada mes te propongo cuánto guardar de lo que sobre, y tú decides.
            </span>
          </div>
        </>
      ) : (
        <p className='campo-mandato__ayuda campo-mandato__ayuda--falta'>
          {errorAlcancias ? "No pude leer tus alcancías de belo. Vuelve a intentarlo en un momento."
            : alcancias ? "No tienes alcancías en belo: crea dos en la app (impuestos y ahorro) y vuelve aquí."
            : "Leyendo tus alcancías de belo…"}
        </p>
      )}

      <div className='campo-mandato'>
        <span className='campo-mandato__etiqueta'>Tu moneda local</span>
        <ElegirMoneda etiqueta='Tu moneda local' valor={r.moneda_local} alCambiar={(m) => cambiar((x) => { x.moneda_local = m; })} />
        <span className='campo-mandato__ayuda'>Convierto a esta moneda lo justo para tus gastos fijos.</span>
      </div>
    </section>
  );
};

// ─── Límites ─────────────────────────────────────────────────────────────────────────────────

/** Qué parte del presupuesto del mes es un monto (null si no son la misma moneda o no hay números). */
function delPresupuesto(valor: MontoConMoneda, presupuesto: MontoConMoneda): number | null {
  const v = Number(valor.monto), p = Number(presupuesto.monto);
  return valor.moneda === presupuesto.moneda && v > 0 && p > 0 ? v / p : null;
}

export const BloqueLimites = ({ reglas, cambiar }: { reglas: Reglas; cambiar: Cambiar }) => {
  const r = reglas;
  const colchon = r.seguridad.saldo_minimo[0] ?? { monto: "0", moneda: "USD" };
  const [abiertos, setAbiertos] = useState<Set<string>>(new Set());
  const alternar = (id: string) => setAbiertos((previos) => {
    const nuevos = new Set(previos);
    if (nuevos.has(id)) nuevos.delete(id); else nuevos.add(id);
    return nuevos;
  });
  const presupuesto = r.pagos.presupuesto_mensual;

  return (
    <section className='panel bloque-mandato' aria-labelledby='bloque-limites'>
      <h2 id='bloque-limites' className='bloque-mandato__titulo'>Tus límites</h2>
      <p className='bloque-mandato__bajada'>Lo que el agente no puede cruzar solo. Toca una regla para cambiarla.</p>
      <div className='reglas'>
        <TarjetaLimite id='mandato-limite' icono='limite' titulo='Pago solo hasta' significado='Lo que pase de ahí, te lo pregunto.'
                       valor={r.pagos.limite_sin_aprobacion} proporcion={delPresupuesto(r.pagos.limite_sin_aprobacion, presupuesto)}
                       abierto={abiertos.has("limite")} alAlternar={() => alternar("limite")}
                       alCambiar={(v) => cambiar((x) => { x.pagos.limite_sin_aprobacion = v; })} />
        <TarjetaLimite id='mandato-presupuesto' icono='presupuesto' titulo='Presupuesto del mes'
                       significado='Entre pagos y gastos fijos, no gasto más que esto.' valor={presupuesto}
                       abierto={abiertos.has("presupuesto")} alAlternar={() => alternar("presupuesto")}
                       alCambiar={(v) => cambiar((x) => { x.pagos.presupuesto_mensual = v; })} />
        <TarjetaLimite id='mandato-colchon' icono='colchon' titulo='Nunca dejarte con menos de'
                       significado='Tu colchón: nada automático lo toca.' valor={colchon}
                       abierto={abiertos.has("colchon")} alAlternar={() => alternar("colchon")}
                       alCambiar={(v) => cambiar((x) => { x.seguridad.saldo_minimo = [v, ...x.seguridad.saldo_minimo.slice(1)]; })} />
        <TarjetaLimite id='mandato-tope' icono='tope' titulo='Pagos automáticos por día, hasta'
                       significado='Un freno por si algo sale mal.' valor={r.seguridad.tope_diario_automatico}
                       proporcion={delPresupuesto(r.seguridad.tope_diario_automatico, presupuesto)}
                       abierto={abiertos.has("tope")} alAlternar={() => alternar("tope")}
                       alCambiar={(v) => cambiar((x) => { x.seguridad.tope_diario_automatico = v; })} />
      </div>
    </section>
  );
};

// ─── Gastos fijos ────────────────────────────────────────────────────────────────────────────

export const BloqueGastos = ({ reglas, cambiar }: { reglas: Reglas; cambiar: Cambiar }) => {
  const gastos = reglas.pagos.gastos_fijos;
  // Un gasto abierto a la vez: la lista no se vuelve una pared de campos.
  const [abierto, setAbierto] = useState<number | null>(null);
  const [nuevo, setNuevo] = useState<number | null>(null);
  const cambiarGasto = (i: number, cambio: Partial<GastoFijo>) =>
    cambiar((x) => { x.pagos.gastos_fijos[i] = { ...x.pagos.gastos_fijos[i], ...cambio }; });
  // El borrador conserva el tipo aunque falte la dirección; al guardar, sin dirección pasa a null.
  const cambiarDestino = (i: number, cambio: { direccion?: string; tipo?: TipoDestino }) =>
    cambiar((x) => {
      const g = x.pagos.gastos_fijos[i];
      g.destino = { direccion: g.destino?.direccion ?? "", tipo: g.destino?.tipo ?? "ALIAS", ...cambio };
    });
  const quitar = (i: number) => {
    cambiar((x) => { x.pagos.gastos_fijos.splice(i, 1); });
    setAbierto((a) => (a === null || a === i ? null : a > i ? a - 1 : a));
    setNuevo(null);
  };
  const agregar = () => {
    cambiar((x) => { x.pagos.gastos_fijos.push({ comercio: "", monto: "", moneda: x.moneda_local, prioridad: 3, destino: null }); });
    setAbierto(gastos.length);
    setNuevo(gastos.length);
  };
  const sinDestino = gastos.filter((g) => g.comercio.trim() && !g.destino?.direccion?.trim()).length;

  return (
    <section className='panel bloque-mandato bloque-mandato--gastos' aria-labelledby='bloque-gastos'>
      <div className='bloque-mandato__encabezado'>
        <h2 id='bloque-gastos' className='bloque-mandato__titulo'>Tus gastos fijos</h2>
        <span className='bloque-mandato__cuenta'>
          {gastos.length} {gastos.length === 1 ? "gasto" : "gastos"}
          {sinDestino > 0 && <span className='bloque-mandato__falta'> · {sinDestino} sin a dónde pagar</span>}
        </span>
      </div>
      <p className='bloque-mandato__bajada'>Los pago yo cada mes, en orden de prioridad. Toca uno para editarlo.</p>

      <ul className='gastos-tarjetas'>
        {gastos.map((g, i) => (
          <li key={i}>
            <TarjetaGasto indice={i} gasto={g} abierto={abierto === i} enfocar={nuevo === i}
                          alAlternar={() => { setAbierto((a) => (a === i ? null : i)); setNuevo(null); }}
                          alCambiar={(c) => cambiarGasto(i, c)} alCambiarDestino={(c) => cambiarDestino(i, c)}
                          alQuitar={() => quitar(i)} />
          </li>
        ))}
      </ul>

      <button type='button' className='gastos-tarjetas__agregar' onClick={agregar}>
        <span className='gastos-tarjetas__mas' aria-hidden='true'>+</span>
        Agregar gasto fijo
      </button>
    </section>
  );
};

// ─── Tu mandato, en palabras ─────────────────────────────────────────────────────────────────

export const PanelEnPalabras = ({ reglas, alcancias }: { reglas: Reglas; alcancias: Alcancia[] }) => (
  <section className='en-palabras' aria-labelledby='titulo-en-palabras' aria-live='polite'>
    <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
      <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
    </svg>
    <h2 id='titulo-en-palabras' className='en-palabras__titulo'>Tus reglas, en palabras</h2>
    <ul className='en-palabras__lista'>
      {enPalabras(reglas, alcancias).map((frase) => <li key={frase}>{frase}</li>)}
    </ul>
    <p className='en-palabras__nota'>Se actualiza mientras lo editas.</p>
  </section>
);
