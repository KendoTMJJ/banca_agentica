import { useState } from "react";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import { MAX_BOLSILLOS, MAX_OBLIGACIONES } from "../../interfaces/reglas/reglas.interface";
import type { Bolsillo, Importancia, Obligacion, Reglas } from "../../interfaces/reglas/reglas.interface";
import { formatearMonto } from "../../utils/formato";
import { problemaApartados } from "../../utils/mandato";
import { Desplegable, Segmentado } from "./TarjetasMandato";

const MONEDAS = ["USD", "USDC", "ARS", "COP", "BRL", "MXN", "PEN", "CLP", "BOB"];

/**
 * Tus apartados: lo que la persona decide separar de cada cobro, cada uno en su alcancía de belo.
 * - Obligaciones (impuestos, una cuota…): % exacto, se aparta primero. Solo si la persona las agrega.
 * - Bolsillos (un viaje, invertir…): el agente recomienda cuánto poner con lo que sobra.
 * Tarjetas desplegables como las de gastos fijos; el aro de un bolsillo se llena hacia su meta.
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

/** Las alcancías de belo como chips. Las que ya usa otro apartado no se ofrecen. */
const ElegirAlcanciaChips = ({ etiqueta, valor, alcancias, ocupadas, alCambiar }: {
  etiqueta: string; valor: string; alcancias: Alcancia[]; ocupadas: Set<string>; alCambiar: (id: string) => void;
}) => {
  const libres = alcancias.filter((a) => a.id === valor || !ocupadas.has(a.id));
  return (
    <div className='campo-mandato gasto__campo--ancho'>
      <span className='campo-mandato__etiqueta'>En qué alcancía de belo</span>
      {libres.length > 0 && (
        <div className='segmentado' role='radiogroup' aria-label={etiqueta}>
          {libres.map((a) => (
            <button key={a.id} type='button' role='radio' aria-checked={a.id === valor}
                    className={`segmentado__opcion ${a.id === valor ? "segmentado__opcion--activa" : ""}`}
                    onClick={() => alCambiar(a.id)}>
              {a.nombre ?? `Alcancía ${a.id}`}
            </button>
          ))}
        </div>
      )}
      <span className={`campo-mandato__ayuda ${libres.length === 0 ? "campo-mandato__ayuda--falta" : ""}`}>
        {libres.length === 0 ? "Todas tus alcancías ya tienen un apartado: crea otra en la app de belo."
          : "Una alcancía por apartado. Tú mueves la plata en belo; yo verifico que llegó."}
      </span>
    </div>
  );
};

/** "20" / "12,5" → número (NaN si no es un número). */
const pctDe = (texto: string) => Number(String(texto).trim().replace(",", "."));

const TarjetaObligacion = ({ indice, obligacion, alcancias, ocupadas, abierto, enfocar, alAlternar, alCambiar, alQuitar }: {
  indice: number; obligacion: Obligacion; alcancias: Alcancia[]; ocupadas: Set<string>; abierto: boolean; enfocar: boolean;
  alAlternar: () => void; alCambiar: (cambio: Partial<Obligacion>) => void; alQuitar: () => void;
}) => {
  const [confirmarQuitar, setConfirmarQuitar] = useState(false);
  const o = obligacion;
  const alcancia = alcancias.find((a) => a.id === o.alcancia);
  const n = pctDe(o.porcentaje);
  const valido = n > 0 && n <= 100;
  const nombre = o.nombre.trim();
  const mover = (signo: 1 | -1) => alCambiar({ porcentaje: String(Math.min(100, Math.max(1, Math.round((valido ? n : 0) + signo)))) });

  return (
    <Desplegable id={`obligacion-${indice}`} abierto={abierto} alAlternar={alAlternar}
                 clase={`gasto obligacion ${alcancia && valido ? "" : "gasto--sin-destino"}`} cabeza={
      <span className='gasto__cabeza'>
        <span className='obligacion__icono' aria-hidden='true'>
          <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
               strokeLinecap='round' strokeLinejoin='round'><path d='M19 5L5 19' /><circle cx='7' cy='7' r='2.5' /><circle cx='17' cy='17' r='2.5' /></svg>
        </span>
        <span className='gasto__textos'>
          <span className='gasto__nombre'>{nombre || "Obligación nueva"}</span>
          <span className='gasto__destino'>
            {!alcancia ? <><span className='gasto__punto' aria-hidden='true' />Falta elegir la alcancía</>
              : `${alcancia.nombre ?? `Alcancía ${alcancia.id}`} · ${valido ? `de cada 100 que te pagan, aparto ${String(n).replace(".", ",")}` : "falta el porcentaje"}`}
          </span>
        </span>
        <span className='gasto__derecha'>
          <span key={o.porcentaje} className='gasto__monto cifra'>{valido ? `${String(n).replace(".", ",")} %` : "— %"}</span>
          <span className='gasto__prioridad obligacion__etiqueta'>Siempre exacto</span>
        </span>
      </span>
    }>
      <div className='gasto__editor'>
        <label className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Qué es</span>
          <input className='campo-pildora' value={o.nombre} maxLength={40} placeholder='p. ej. Impuestos o Cuota del crédito'
                 autoFocus={enfocar} onChange={(e) => alCambiar({ nombre: e.target.value })} />
        </label>
        <div className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Qué parte de cada cobro</span>
          <div className='obligacion__porcentaje'>
            <div className='paso-a-paso'>
              <button type='button' className='paso-a-paso__boton' aria-label='Un punto menos' onClick={() => mover(-1)}>−</button>
              <input className={`campo-pildora cifra paso-a-paso__campo ${valido ? "" : "campo-pildora--falta"}`} inputMode='decimal'
                     value={o.porcentaje} aria-label={`Porcentaje para ${nombre || "esta obligación"}`}
                     onChange={(e) => alCambiar({ porcentaje: e.target.value })} />
              <button type='button' className='paso-a-paso__boton' aria-label='Un punto más' onClick={() => mover(1)}>+</button>
            </div>
            <span className='paso-a-paso__unidad'>% de cada cobro</span>
          </div>
          <span className='campo-mandato__ayuda'>Siempre exacto y antes que todo: la IA nunca decide este número.</span>
        </div>
        <ElegirAlcanciaChips etiqueta={`Alcancía de ${nombre || "esta obligación"}`} valor={o.alcancia}
                             alcancias={alcancias} ocupadas={ocupadas} alCambiar={(id) => alCambiar({ alcancia: id })} />
        <div className='gasto__pie'>
          {confirmarQuitar ? (
            <>
              <span className='campo-mandato__ayuda'>¿Quitar {nombre || "esta obligación"}? Dejo de apartarla de tus cobros.</span>
              <button type='button' className='boton boton--contorno boton--chico gasto__quitar' onClick={alQuitar}>Sí, quitar</button>
              <button type='button' className='boton boton--fantasma boton--chico' onClick={() => setConfirmarQuitar(false)}>Cancelar</button>
            </>
          ) : (
            <button type='button' className='boton boton--fantasma boton--chico gasto__quitar' onClick={() => setConfirmarQuitar(true)}>
              Quitar obligación
            </button>
          )}
        </div>
      </div>
    </Desplegable>
  );
};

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

        <ElegirAlcanciaChips etiqueta={`Alcancía de ${nombre || "este bolsillo"}`} valor={b.alcancia}
                             alcancias={alcancias} ocupadas={ocupadas} alCambiar={(id) => alCambiar({ alcancia: id })} />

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

export const BloqueApartados = ({ reglas, cambiar, alcancias, errorAlcancias = null }: {
  reglas: Reglas; cambiar: Cambiar; alcancias: Alcancia[] | null; errorAlcancias?: string | null;
}) => {
  const obligaciones = reglas.ingresos.obligaciones ?? [];
  const bolsillos = reglas.ingresos.bolsillos ?? [];
  const lista = alcancias ?? [];
  // Un apartado abierto a la vez, como los gastos fijos: "o-0" (obligación) o "b-1" (bolsillo).
  const [abierto, setAbierto] = useState<string | null>(null);
  const [nuevo, setNuevo] = useState<string | null>(null);

  /** Alcancías que usan los demás apartados (sin contar el que se está editando). */
  const usadas = (salvo: string | null) => new Set([
    ...obligaciones.filter((_, i) => `o-${i}` !== salvo).map((o) => o.alcancia),
    ...bolsillos.filter((_, i) => `b-${i}` !== salvo).map((b) => b.alcancia),
  ].filter(Boolean));
  const libre = lista.find((a) => !usadas(null).has(a.id));
  const sinAlcancia = alcancias != null && !libre;
  const problema = problemaApartados(reglas);

  const alternar = (clave: string) => { setAbierto((a) => (a === clave ? null : clave)); setNuevo(null); };
  const quitar = (tipo: "o" | "b", i: number) => {
    cambiar((x) => { (tipo === "o" ? x.ingresos.obligaciones : x.ingresos.bolsillos).splice(i, 1); });
    setAbierto(null);
    setNuevo(null);
  };
  const agregarObligacion = (nombre = "") => {
    cambiar((x) => {
      x.ingresos.obligaciones = x.ingresos.obligaciones ?? [];
      x.ingresos.obligaciones.push({ id: "", nombre, porcentaje: nombre === "Impuestos" ? "20" : "", alcancia: libre?.id ?? "" });
    });
    setAbierto(`o-${obligaciones.length}`);
    setNuevo(`o-${obligaciones.length}`);
  };
  const agregarBolsillo = () => {
    cambiar((x) => {
      x.ingresos.bolsillos = x.ingresos.bolsillos ?? [];
      x.ingresos.bolsillos.push({ id: "", nombre: "", alcancia: libre?.id ?? "", meta_monto: null, meta_moneda: null,
                                  meta_fecha: null, importancia: "media" });
    });
    setAbierto(`b-${bolsillos.length}`);
    setNuevo(`b-${bolsillos.length}`);
  };
  const tieneImpuestos = obligaciones.some((o) => o.nombre.trim().toLocaleLowerCase("es") === "impuestos");

  return (
    <section className='panel bloque-mandato bloque-mandato--gastos' aria-labelledby='bloque-apartados'>
      <div className='bloque-mandato__encabezado'>
        <h2 id='bloque-apartados' className='bloque-mandato__titulo'>Tus apartados</h2>
        <span className='bloque-mandato__cuenta'>
          {obligaciones.length + bolsillos.length} {obligaciones.length + bolsillos.length === 1 ? "apartado" : "apartados"}
        </span>
      </div>
      <p className='bloque-mandato__bajada'>
        Lo que separas de cada cobro, cada cosa en su alcancía de belo. Agrega solo lo que necesites.
      </p>
      {alcancias == null && (
        <p className='campo-mandato__ayuda campo-mandato__ayuda--falta'>
          {errorAlcancias ? "No pude leer tus alcancías de belo. Vuelve a intentarlo en un momento." : "Leyendo tus alcancías de belo…"}
        </p>
      )}

      {/* ── Obligaciones ── */}
      <div className='apartados__grupo'>
        <div className='apartados__cabeza'>
          <h3 className='apartados__titulo'>Obligaciones</h3>
          <span className='apartados__explica'>Un % exacto de cada cobro, antes que todo.</span>
        </div>
        {obligaciones.length === 0 ? (
          <p className='bolsillos__vacio'>
            No apartas nada fijo. Si pagas impuestos por tu cuenta o tienes una cuota, agrégala y la separo de cada cobro.
          </p>
        ) : (
          <ul className='gastos-tarjetas'>
            {obligaciones.map((o, i) => (
              <li key={i}>
                <TarjetaObligacion indice={i} obligacion={o} alcancias={lista} ocupadas={usadas(`o-${i}`)}
                                   abierto={abierto === `o-${i}`} enfocar={nuevo === `o-${i}`} alAlternar={() => alternar(`o-${i}`)}
                                   alCambiar={(c) => cambiar((x) => { x.ingresos.obligaciones[i] = { ...x.ingresos.obligaciones[i], ...c }; })}
                                   alQuitar={() => quitar("o", i)} />
              </li>
            ))}
          </ul>
        )}
        {obligaciones.length < MAX_OBLIGACIONES && (
          <div className='apartados__agregar'>
            {!tieneImpuestos && (
              <button type='button' className='segmentado__opcion' disabled={sinAlcancia} onClick={() => agregarObligacion("Impuestos")}>
                + Impuestos
              </button>
            )}
            <button type='button' className='segmentado__opcion' disabled={sinAlcancia} onClick={() => agregarObligacion()}>
              + Otra obligación
            </button>
          </div>
        )}
      </div>

      {/* ── Bolsillos ── */}
      <div className='apartados__grupo'>
        <div className='apartados__cabeza'>
          <h3 className='apartados__titulo'>Bolsillos</h3>
          <span className='apartados__explica'>
            Tus metas. Con lo que sobre después de obligaciones y gastos fijos te propongo cuánto poner en cada una;
            si no queda liquidez, no te propongo guardar.
          </span>
        </div>
        {bolsillos.length === 0 ? (
          <p className='bolsillos__vacio'>Sin bolsillos, lo que sobra queda en tu cuenta. Agrega uno y te propongo cuánto guardar.</p>
        ) : (
          <ul className='gastos-tarjetas'>
            {bolsillos.map((b, i) => (
              <li key={i}>
                <TarjetaBolsillo indice={i} bolsillo={b} alcancias={lista} ocupadas={usadas(`b-${i}`)} abierto={abierto === `b-${i}`}
                                 enfocar={nuevo === `b-${i}`} alAlternar={() => alternar(`b-${i}`)}
                                 alCambiar={(c) => cambiar((x) => { x.ingresos.bolsillos[i] = { ...x.ingresos.bolsillos[i], ...c }; })}
                                 alQuitar={() => quitar("b", i)} />
              </li>
            ))}
          </ul>
        )}
        <button type='button' className='gastos-tarjetas__agregar' onClick={agregarBolsillo}
                disabled={bolsillos.length >= MAX_BOLSILLOS || sinAlcancia}>
          <span className='gastos-tarjetas__mas' aria-hidden='true'>+</span>
          {bolsillos.length >= MAX_BOLSILLOS ? `Llegaste a ${MAX_BOLSILLOS} bolsillos` : "Agregar bolsillo"}
        </button>
      </div>

      {sinAlcancia && (
        <p className='campo-mandato__ayuda'>Todas tus alcancías ya tienen un apartado. Para uno nuevo, crea otra alcancía en la app de belo.</p>
      )}
      {problema && (obligaciones.length + bolsillos.length > 0) && (
        <p className='campo-mandato__ayuda campo-mandato__ayuda--falta' role='status'>{problema}</p>
      )}
    </section>
  );
};
