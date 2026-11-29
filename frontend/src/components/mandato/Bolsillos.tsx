import { useState } from "react";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import { MAX_BOLSILLOS } from "../../interfaces/reglas/reglas.interface";
import type { Bolsillo, Importancia, Reglas } from "../../interfaces/reglas/reglas.interface";
import { formatearMonto } from "../../utils/formato";
import { problemaBolsillos } from "../../utils/mandato";
import { Desplegable, Segmentado } from "./TarjetasMandato";

const MONEDAS = ["USD", "USDC", "ARS", "COP", "BRL", "MXN", "PEN", "CLP", "BOB"];

/**
 * Bolsillos: las metas de la persona, cada una en una alcancía de belo. Tarjetas desplegables como
 * las de gastos fijos; el aro de cada una se llena con lo que ya hay guardado hacia la meta.
 */

type Cambiar = (cambio: (r: Reglas) => void) => void;

const IMPORTANCIAS = ["alta", "media", "baja"] as const satisfies readonly Importancia[];
const TEXTO_IMPORTANCIA: Record<Importancia, string> = { alta: "Alta", media: "Media", baja: "Baja" };
const RADIO = 19;
const VUELTA = 2 * Math.PI * RADIO;

/** Cuánto de la meta ya está en la alcancía (0–1), o null si no hay meta o no se puede comparar. */
function avanceDe(b: Bolsillo, alcancia: Alcancia | undefined): number | null {
  const meta = Number(b.meta_monto?.replace(",", "."));
  const saldo = Number(alcancia?.saldo);
  if (!(meta > 0) || !alcancia || !Number.isFinite(saldo)) return null;
  if (b.meta_moneda && alcancia.moneda && b.meta_moneda !== alcancia.moneda) return null;
  return Math.min(Math.max(saldo / meta, 0), 1);
}

/** "mar 2027" a partir de "2027-03-01". */
function mesAnio(fecha: string): string {
  const [anio, mes] = fecha.split("-").map(Number);
  if (!anio || !mes) return fecha;
  return new Date(anio, mes - 1, 1).toLocaleDateString("es", { month: "short", year: "numeric" }).replace(".", "");
}

/** La inicial del bolsillo dentro de un aro que se llena hacia la meta. */
export const AroBolsillo = ({ nombre, avance, color }: { nombre: string; avance: number | null; color: number }) => (
  <span className={`bolsillo-aro bolsillo--c${color}`} aria-hidden='true'>
    <svg viewBox='0 0 44 44' className='bolsillo-aro__svg'>
      <circle className='bolsillo-aro__pista' cx='22' cy='22' r={RADIO} />
      {avance != null && avance > 0 && (
        <circle className='bolsillo-aro__avance' cx='22' cy='22' r={RADIO} transform='rotate(-90 22 22)'
                strokeDasharray={`${VUELTA * avance} ${VUELTA}`} />
      )}
    </svg>
    <span className='bolsillo-aro__inicial'>{(nombre.trim() || "?").charAt(0).toLocaleUpperCase("es")}</span>
  </span>
);

const TarjetaBolsillo = ({ indice, bolsillo, alcancias, ocupadas, abierto, enfocar, alAlternar, alCambiar, alQuitar }: {
  indice: number; bolsillo: Bolsillo; alcancias: Alcancia[]; ocupadas: Set<string>; abierto: boolean; enfocar: boolean;
  alAlternar: () => void; alCambiar: (cambio: Partial<Bolsillo>) => void; alQuitar: () => void;
}) => {
  const [confirmarQuitar, setConfirmarQuitar] = useState(false);
  const b = bolsillo;
  const id = `bolsillo-${indice}`;
  const alcancia = alcancias.find((a) => a.id === b.alcancia);
  const avance = avanceDe(b, alcancia);
  const monedaMeta = b.meta_moneda || alcancia?.moneda || "USD";
  const meta = Number(b.meta_monto?.replace(",", "."));
  const nombre = b.nombre.trim();

  const linea = !alcancia
    ? <><span className='gasto__punto' aria-hidden='true' />Falta elegir la alcancía</>
    : meta > 0
      ? `${alcancia.nombre ?? `Alcancía ${alcancia.id}`} · ${avance != null ? `${Math.round(avance * 100)}% de la meta` : "con meta"}${b.meta_fecha ? ` · para ${mesAnio(b.meta_fecha)}` : ""}`
      : `${alcancia.nombre ?? `Alcancía ${alcancia.id}`} · sin meta`;

  return (
    <Desplegable id={id} abierto={abierto} alAlternar={alAlternar}
                 clase={`gasto bolsillo ${alcancia ? "" : "gasto--sin-destino"}`} cabeza={
      <span className='gasto__cabeza'>
        <AroBolsillo nombre={b.nombre} avance={avance} color={(indice % MAX_BOLSILLOS) + 1} />
        <span className='gasto__textos'>
          <span className='gasto__nombre'>{nombre || "Bolsillo nuevo"}</span>
          <span className='gasto__destino'>{linea}</span>
        </span>
        <span className='gasto__derecha'>
          <span key={`${b.meta_monto}${monedaMeta}`} className='gasto__monto cifra'>
            {meta > 0 ? <><span className='bolsillo__rotulo'>Meta</span>{formatearMonto(meta, monedaMeta)}</>
              : alcancia?.saldo && alcancia.moneda
                ? <><span className='bolsillo__rotulo'>Hoy</span>{formatearMonto(alcancia.saldo, alcancia.moneda)}</> : "—"}
          </span>
          <span className={`gasto__prioridad bolsillo__importancia bolsillo__importancia--${b.importancia}`}>
            Importancia {TEXTO_IMPORTANCIA[b.importancia].toLocaleLowerCase("es")}
          </span>
        </span>
      </span>
    }>
      <div className='gasto__editor'>
        <label className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Para qué es</span>
          <input className='campo-pildora' value={b.nombre} maxLength={40} placeholder='p. ej. Viaje a Cartagena' autoFocus={enfocar}
                 onChange={(e) => alCambiar({ nombre: e.target.value })} />
        </label>

        <div className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>En qué alcancía de belo</span>
          <div className='segmentado' role='radiogroup' aria-label={`Alcancía de ${nombre || "este bolsillo"}`}>
            {alcancias.map((a) => {
              const elegida = a.id === b.alcancia;
              const tomada = !elegida && ocupadas.has(a.id);
              return (
                <button key={a.id} type='button' role='radio' aria-checked={elegida} disabled={tomada}
                        title={tomada ? "Ya la usa otro bolsillo o los impuestos" : undefined}
                        aria-label={`${a.nombre ?? `Alcancía ${a.id}`}${tomada ? " (ya en uso)" : ""}`}
                        className={`segmentado__opcion ${elegida ? "segmentado__opcion--activa" : ""}`}
                        onClick={() => alCambiar({ alcancia: a.id })}>
                  {a.nombre ?? `Alcancía ${a.id}`}
                </button>
              );
            })}
          </div>
          <span className='campo-mandato__ayuda'>
            {alcancias.length === 0 ? "No hay alcancías en tu cuenta de belo: crea una en la app."
              : "Una alcancía por bolsillo. Tú mueves la plata en belo; yo verifico que llegó."}
          </span>
        </div>

        <label className='campo-mandato'>
          <span className='campo-mandato__etiqueta'>Meta (opcional)</span>
          <input className='campo-pildora cifra campo-pildora--monto' inputMode='decimal' value={b.meta_monto ?? ""}
                 placeholder='p. ej. 1500' onChange={(e) => alCambiar({ meta_monto: e.target.value })} />
        </label>
        <label className='campo-mandato'>
          <span className='campo-mandato__etiqueta'>Moneda de la meta</span>
          <select className='campo-pildora' value={b.meta_moneda ?? ""} onChange={(e) => alCambiar({ meta_moneda: e.target.value || null })}>
            <option value=''>La de la alcancía{alcancia?.moneda ? ` (${alcancia.moneda})` : ""}</option>
            {MONEDAS.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
        <label className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Para cuándo (opcional)</span>
          <input type='date' className='campo-pildora bolsillo__fecha' value={b.meta_fecha ?? ""}
                 onChange={(e) => alCambiar({ meta_fecha: e.target.value || null })} />
          <span className='campo-mandato__ayuda'>Con meta y fecha calculo cuánto convendría poner cada mes para llegar.</span>
        </label>

        <div className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Importancia</span>
          <Segmentado etiqueta={`Importancia de ${nombre || "este bolsillo"}`} opciones={IMPORTANCIAS}
                      valor={b.importancia} alCambiar={(v) => alCambiar({ importancia: v })} texto={(v) => TEXTO_IMPORTANCIA[v]} />
          <span className='campo-mandato__ayuda'>Si lo que sobra no alcanza para todos, los más importantes reciben primero.</span>
        </div>

        <div className='gasto__pie'>
          {confirmarQuitar ? (
            <>
              <span className='campo-mandato__ayuda'>¿Quitar {nombre || "este bolsillo"}? La plata sigue en tu alcancía.</span>
              <button type='button' className='boton boton--contorno boton--chico gasto__quitar' onClick={alQuitar}>Sí, quitar</button>
              <button type='button' className='boton boton--fantasma boton--chico' onClick={() => setConfirmarQuitar(false)}>Cancelar</button>
            </>
          ) : (
            <button type='button' className='boton boton--fantasma boton--chico gasto__quitar' onClick={() => setConfirmarQuitar(true)}>
              Quitar bolsillo
            </button>
          )}
        </div>
      </div>
    </Desplegable>
  );
};

export const BloqueBolsillos = ({ reglas, cambiar, alcancias }: {
  reglas: Reglas; cambiar: Cambiar; alcancias: Alcancia[] | null;
}) => {
  const bolsillos = reglas.ingresos.bolsillos ?? [];
  const lista = alcancias ?? [];
  // Uno abierto a la vez, como los gastos fijos.
  const [abierto, setAbierto] = useState<number | null>(null);
  const [nuevo, setNuevo] = useState<number | null>(null);

  const usadas = (salvo: number | null) => new Set([
    reglas.ingresos.alcancia_impuestos,
    ...bolsillos.filter((_, i) => i !== salvo).map((b) => b.alcancia),
  ].filter(Boolean));
  const libre = lista.find((a) => !usadas(null).has(a.id));
  const lleno = bolsillos.length >= MAX_BOLSILLOS;
  const problema = problemaBolsillos(reglas);

  const cambiarBolsillo = (i: number, cambio: Partial<Bolsillo>) =>
    cambiar((x) => { x.ingresos.bolsillos[i] = { ...x.ingresos.bolsillos[i], ...cambio }; });
  const quitar = (i: number) => {
    cambiar((x) => { x.ingresos.bolsillos.splice(i, 1); });
    setAbierto((a) => (a === null || a === i ? null : a > i ? a - 1 : a));
    setNuevo(null);
  };
  const agregar = () => {
    cambiar((x) => {
      x.ingresos.bolsillos = x.ingresos.bolsillos ?? [];
      x.ingresos.bolsillos.push({ id: "", nombre: "", alcancia: libre?.id ?? "", meta_monto: null, meta_moneda: null,
                                  meta_fecha: null, importancia: "media" });
    });
    setAbierto(bolsillos.length);
    setNuevo(bolsillos.length);
  };

  return (
    <section className='panel bloque-mandato bloque-mandato--gastos' aria-labelledby='bloque-bolsillos'>
      <div className='bloque-mandato__encabezado'>
        <h2 id='bloque-bolsillos' className='bloque-mandato__titulo'>Tus bolsillos</h2>
        <span className='bloque-mandato__cuenta'>{bolsillos.length} de {MAX_BOLSILLOS}</span>
      </div>
      <p className='bloque-mandato__bajada'>
        Tus metas: un viaje, invertir, un fondo para imprevistos. En cada cobro, después de impuestos y gastos fijos,
        te propongo cuánto poner en cada una. Si no queda liquidez, no te propongo guardar.
      </p>

      {bolsillos.length === 0 ? (
        <p className='bolsillos__vacio'>Sin bolsillos, lo que sobra queda en tu cuenta. Agrega uno y te propongo cuánto guardar.</p>
      ) : (
        <ul className='gastos-tarjetas'>
          {bolsillos.map((b, i) => (
            <li key={i}>
              <TarjetaBolsillo indice={i} bolsillo={b} alcancias={lista} ocupadas={usadas(i)} abierto={abierto === i}
                               enfocar={nuevo === i} alAlternar={() => { setAbierto((a) => (a === i ? null : i)); setNuevo(null); }}
                               alCambiar={(c) => cambiarBolsillo(i, c)} alQuitar={() => quitar(i)} />
            </li>
          ))}
        </ul>
      )}

      {problema && bolsillos.length > 0 && (
        <p className='campo-mandato__ayuda campo-mandato__ayuda--falta' role='status'>{problema}</p>
      )}

      <button type='button' className='gastos-tarjetas__agregar' onClick={agregar} disabled={lleno || (alcancias != null && !libre)}>
        <span className='gastos-tarjetas__mas' aria-hidden='true'>+</span>
        {lleno ? `Llegaste a ${MAX_BOLSILLOS} bolsillos` : alcancias != null && !libre
          ? "Crea otra alcancía en belo para un bolsillo nuevo" : "Agregar bolsillo"}
      </button>
    </section>
  );
};
