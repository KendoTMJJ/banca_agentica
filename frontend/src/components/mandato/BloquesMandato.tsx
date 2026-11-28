import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import { TIPOS_DESTINO } from "../../interfaces/reglas/reglas.interface";
import type { GastoFijo, MontoConMoneda, Reglas, TipoDestino } from "../../interfaces/reglas/reglas.interface";
import { formatearMonto, formatearPorcentaje } from "../../utils/formato";
import { alcanciasRepetidas, enPalabras, nombreGasto } from "../../utils/mandato";

/**
 * Bloques del mandato (mandato.dc.html). Son los mismos en /mandato y en el onboarding
 * (/bienvenida): cada uno edita una parte del borrador con `cambiar`.
 */

export type Cambiar = (cambio: (r: Reglas) => void) => void;

const MONEDAS_LOCALES: [string, string][] = [
  ["ARS", "Argentina"], ["COP", "Colombia"], ["BRL", "Brasil"], ["MXN", "México"],
  ["PEN", "Perú"], ["CLP", "Chile"], ["BOB", "Bolivia"],
];
const MONEDAS = ["USD", ...MONEDAS_LOCALES.map(([m]) => m)];

const Check = () => (
  <svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='3'
       strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    <path d='M5 12l5 5 9-10' />
  </svg>
);

// ─── Campos ──────────────────────────────────────────────────────────────────────────────────

const CampoMonto = ({ id, etiqueta, ayuda, valor, alCambiar }: {
  id: string; etiqueta: string; ayuda: string; valor: MontoConMoneda; alCambiar: (v: MontoConMoneda) => void;
}) => (
  <div className='campo-mandato'>
    <label htmlFor={id} className='campo-mandato__etiqueta'>{etiqueta}</label>
    <div className='campo-mandato__fila'>
      <input id={id} className='campo-pildora campo-pildora--monto cifra' inputMode='decimal' value={valor.monto}
             aria-describedby={`${id}-ayuda`} onChange={(e) => alCambiar({ ...valor, monto: e.target.value })} />
      <select className='campo-pildora' aria-label={`${etiqueta}: moneda`} value={valor.moneda}
              onChange={(e) => alCambiar({ ...valor, moneda: e.target.value })}>
        {MONEDAS.map((m) => <option key={m}>{m}</option>)}
      </select>
    </div>
    <span id={`${id}-ayuda`} className='campo-mandato__ayuda'>{ayuda}</span>
  </div>
);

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
  return (
    <section className='panel bloque-mandato' aria-labelledby='bloque-cobro'>
      <h2 id='bloque-cobro' className='bloque-mandato__titulo'>Cada cobro</h2>

      <div className='campo-mandato'>
        <label htmlFor='mandato-impuestos' className='campo-mandato__etiqueta'>Para impuestos</label>
        <div className='campo-mandato__fila'>
          <input id='mandato-impuestos' className='campo-pildora campo-pildora--pct cifra' inputMode='decimal'
                 value={r.ingresos.porcentaje_impuestos} aria-describedby='mandato-impuestos-ayuda'
                 onChange={(e) => cambiar((x) => { x.ingresos.porcentaje_impuestos = e.target.value; })} />
          <span className='campo-mandato__unidad'>% de cada cobro</span>
        </div>
        <span id='mandato-impuestos-ayuda' className='campo-mandato__ayuda'>Siempre exacto. La IA nunca decide este número.</span>
      </div>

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
        <label htmlFor='mandato-moneda' className='campo-mandato__etiqueta'>Tu moneda local</label>
        <select id='mandato-moneda' className='campo-pildora campo-pildora--select' value={r.moneda_local}
                aria-describedby='mandato-moneda-ayuda' onChange={(e) => cambiar((x) => { x.moneda_local = e.target.value; })}>
          {MONEDAS_LOCALES.map(([m, pais]) => <option key={m} value={m}>{m} · {pais}</option>)}
        </select>
        <span id='mandato-moneda-ayuda' className='campo-mandato__ayuda'>Convierto a esta moneda lo justo para tus gastos fijos.</span>
      </div>
    </section>
  );
};

// ─── Límites ─────────────────────────────────────────────────────────────────────────────────

export const BloqueLimites = ({ reglas, cambiar }: { reglas: Reglas; cambiar: Cambiar }) => {
  const r = reglas;
  const colchon = r.seguridad.saldo_minimo[0] ?? { monto: "0", moneda: "USD" };
  return (
    <section className='panel bloque-mandato' aria-labelledby='bloque-limites'>
      <h2 id='bloque-limites' className='bloque-mandato__titulo'>Tus límites</h2>
      <div className='bloque-mandato__campos'>
        <CampoMonto id='mandato-limite' etiqueta='Pago solo hasta' ayuda='Lo que pase de ahí, te lo pregunto.'
                    valor={r.pagos.limite_sin_aprobacion} alCambiar={(v) => cambiar((x) => { x.pagos.limite_sin_aprobacion = v; })} />
        <CampoMonto id='mandato-presupuesto' etiqueta='Presupuesto del mes' ayuda='Entre pagos y gastos fijos, no gasto más que esto.'
                    valor={r.pagos.presupuesto_mensual} alCambiar={(v) => cambiar((x) => { x.pagos.presupuesto_mensual = v; })} />
        <CampoMonto id='mandato-colchon' etiqueta='Nunca dejarte con menos de' ayuda='Tu colchón: nada automático lo toca.'
                    valor={colchon}
                    alCambiar={(v) => cambiar((x) => { x.seguridad.saldo_minimo = [v, ...x.seguridad.saldo_minimo.slice(1)]; })} />
        <CampoMonto id='mandato-tope' etiqueta='Pagos automáticos por día, hasta' ayuda='Un freno por si algo sale mal.'
                    valor={r.seguridad.tope_diario_automatico}
                    alCambiar={(v) => cambiar((x) => { x.seguridad.tope_diario_automatico = v; })} />
      </div>
    </section>
  );
};

// ─── Gastos fijos ────────────────────────────────────────────────────────────────────────────

export const BloqueGastos = ({ reglas, cambiar }: { reglas: Reglas; cambiar: Cambiar }) => {
  const gastos = reglas.pagos.gastos_fijos;
  const cambiarGasto = (i: number, cambio: Partial<GastoFijo>) =>
    cambiar((x) => { x.pagos.gastos_fijos[i] = { ...x.pagos.gastos_fijos[i], ...cambio }; });
  // El borrador conserva el tipo aunque falte la dirección; al guardar, sin dirección pasa a null.
  const cambiarDestino = (i: number, cambio: { direccion?: string; tipo?: TipoDestino }) =>
    cambiar((x) => {
      const g = x.pagos.gastos_fijos[i];
      g.destino = { direccion: g.destino?.direccion ?? "", tipo: g.destino?.tipo ?? "ALIAS", ...cambio };
    });
  const sinDestino = gastos.filter((g) => g.comercio.trim() && !g.destino?.direccion?.trim());

  return (
    <section className='panel bloque-mandato bloque-mandato--gastos' aria-labelledby='bloque-gastos'>
      <h2 id='bloque-gastos' className='bloque-mandato__titulo'>Tus gastos fijos</h2>
      <p className='bloque-mandato__bajada'>
        Prioridad 1 es lo primero que pago si no alcanza. Solo le pago a la dirección que pongas aquí, nunca a la que traiga una factura.
      </p>

      <div className='gastos-fijos'>
        <div className='gastos-fijos__cabecera' aria-hidden='true'>
          <span className='gastos-fijos__col--gasto'>Gasto</span>
          <span className='gastos-fijos__col--monto'>Monto</span>
          <span className='gastos-fijos__col--moneda'>Moneda</span>
          <span className='gastos-fijos__col--prioridad'>Prioridad</span>
          <span className='gastos-fijos__col--tipo'>Tipo</span>
          <span className='gastos-fijos__col--direccion'>Dirección de pago</span>
        </div>
        <ul className='gastos-fijos__lista'>
          {gastos.map((g, i) => {
            const falta = !g.destino?.direccion?.trim();
            const nombre = nombreGasto(g.comercio) || "gasto";
            return (
              <li key={i} className='gastos-fijos__fila'>
                {/* Cada campo con su rótulo: en el celular la cabecera de columnas no se ve */}
                <label className='gastos-fijos__celda gastos-fijos__col--gasto'>
                  <span className='gastos-fijos__rotulo'>Gasto</span>
                  <input className='campo-pildora gastos-fijos__nombre' value={g.comercio} placeholder='p. ej. alquiler'
                         onChange={(e) => cambiarGasto(i, { comercio: e.target.value })} />
                </label>
                <label className='gastos-fijos__celda gastos-fijos__col--monto'>
                  <span className='gastos-fijos__rotulo'>Monto</span>
                  <input className='campo-pildora cifra gastos-fijos__monto' inputMode='decimal' value={g.monto}
                         onChange={(e) => cambiarGasto(i, { monto: e.target.value })} />
                </label>
                <label className='gastos-fijos__celda gastos-fijos__col--moneda'>
                  <span className='gastos-fijos__rotulo'>Moneda</span>
                  <select className='campo-pildora' value={g.moneda} onChange={(e) => cambiarGasto(i, { moneda: e.target.value })}>
                    {MONEDAS.map((m) => <option key={m}>{m}</option>)}
                  </select>
                </label>
                <label className='gastos-fijos__celda gastos-fijos__col--prioridad'>
                  <span className='gastos-fijos__rotulo'>Prioridad</span>
                  <select className='campo-pildora' value={g.prioridad} onChange={(e) => cambiarGasto(i, { prioridad: Number(e.target.value) })}>
                    {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </label>
                <label className='gastos-fijos__celda gastos-fijos__col--tipo'>
                  <span className='gastos-fijos__rotulo'>Tipo</span>
                  <select className='campo-pildora' value={g.destino?.tipo ?? "ALIAS"}
                          onChange={(e) => cambiarDestino(i, { tipo: e.target.value as TipoDestino })}>
                    {TIPOS_DESTINO.map((t) => <option key={t}>{t}</option>)}
                  </select>
                </label>
                <label className='gastos-fijos__celda gastos-fijos__col--direccion'>
                  <span className='gastos-fijos__rotulo'>Dirección de pago</span>
                  <input className={`campo-pildora ${falta ? "campo-pildora--falta" : ""}`} value={g.destino?.direccion ?? ""}
                         placeholder='Falta a dónde pagar' onChange={(e) => cambiarDestino(i, { direccion: e.target.value })} />
                </label>
                <button type='button' className='quitar' aria-label={`Quitar ${nombre}`}
                        onClick={() => cambiar((x) => { x.pagos.gastos_fijos.splice(i, 1); })}>
                  <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.6' aria-hidden='true'>
                    <path d='M6 6l12 12M18 6L6 18' />
                  </svg>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {sinDestino.map((g) => (
        <p key={g.comercio} className='campo-mandato__ayuda campo-mandato__ayuda--falta'>
          Mientras {nombreGasto(g.comercio)} no tenga a dónde pagarse, no lo propongo.
        </p>
      ))}

      <button type='button' className='boton boton--contorno boton--chico bloque-mandato__agregar'
              onClick={() => cambiar((x) => { x.pagos.gastos_fijos.push({ comercio: "", monto: "", moneda: x.moneda_local, prioridad: 3, destino: null }); })}>
        Agregar gasto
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
    <h2 id='titulo-en-palabras' className='en-palabras__titulo'>Tu mandato, en palabras</h2>
    <ul className='en-palabras__lista'>
      {enPalabras(reglas, alcancias).map((frase) => <li key={frase}>{frase}</li>)}
    </ul>
    <p className='en-palabras__nota'>Se actualiza mientras lo editas.</p>
  </section>
);
