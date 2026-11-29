import { useState, type ReactNode } from "react";
import { TIPOS_DESTINO } from "../../interfaces/reglas/reglas.interface";
import type { GastoFijo, MontoConMoneda, TipoDestino } from "../../interfaces/reglas/reglas.interface";
import { formatearMonto } from "../../utils/formato";
import Bandera from "../shared/Bandera";
import { nombreGasto } from "../../utils/mandato";

/**
 * Tarjetas desplegables del mandato: cerradas dicen la regla de un vistazo; abiertas, se edita.
 * El cuerpo cerrado queda `inert` (ni el teclado ni el lector de pantalla entran ahí).
 */

const Chevron = () => (
  <svg className='desplegable__chevron' width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor'
       strokeWidth='2.4' strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    <path d='M6 9l6 6 6-6' />
  </svg>
);

export const Desplegable = ({ id, abierto, alAlternar, cabeza, children, clase = "" }: {
  id: string; abierto: boolean; alAlternar: () => void; cabeza: ReactNode; children: ReactNode; clase?: string;
}) => (
  <div className={`desplegable ${abierto ? "desplegable--abierto" : ""} ${clase}`}>
    <button type='button' className='desplegable__cabeza' aria-expanded={abierto} aria-controls={`${id}-cuerpo`}
            onClick={alAlternar}>
      {cabeza}
      <Chevron />
    </button>
    <div id={`${id}-cuerpo`} className='desplegable__cuerpo' inert={!abierto}>
      <div className='desplegable__interior'>{children}</div>
    </div>
  </div>
);

/** Botones de una sola opción (prioridad, tipo de destino): más rápidos que un select. */
export const Segmentado = <T extends string | number>({ etiqueta, opciones, valor, alCambiar, texto }: {
  etiqueta: string; opciones: readonly T[]; valor: T; alCambiar: (v: T) => void; texto?: (v: T) => string;
}) => (
  <div className='segmentado' role='radiogroup' aria-label={etiqueta}>
    {opciones.map((o) => (
      <button key={String(o)} type='button' role='radio' aria-checked={o === valor}
              className={`segmentado__opcion ${o === valor ? "segmentado__opcion--activa" : ""}`} onClick={() => alCambiar(o)}>
        {texto ? texto(o) : String(o)}
      </button>
    ))}
  </div>
);

// ─── Límites ─────────────────────────────────────────────────────────────────────────────────

const ICONOS: Record<string, ReactNode> = {
  limite: <path d='M12 3v13M7 11l5 5 5-5M5 21h14' />,
  presupuesto: <><rect x='3' y='5' width='18' height='16' rx='3' /><path d='M3 10h18M8 3v4M16 3v4' /></>,
  colchon: <path d='M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z' />,
  tope: <><path d='M4 18a8 8 0 1 1 16 0' /><path d='M12 18l4-6' /></>,
};

const MONEDAS = ["USD", "ARS", "COP", "BRL", "MXN", "PEN", "CLP", "BOB"];

/** De a cuánto sube el − / +: la mitad de la potencia de 10 del monto (50 → 5, 800 → 50). */
function paso(valor: number): number {
  if (!Number.isFinite(valor) || valor <= 0) return 1;
  return Math.max(1, 10 ** Math.floor(Math.log10(valor)) / 2);
}

function numero(texto: string): number {
  return Number(String(texto).replace(",", "."));
}

export const TarjetaLimite = ({ id, icono, titulo, significado, valor, alCambiar, abierto, alAlternar, proporcion }: {
  id: string; icono: keyof typeof ICONOS; titulo: string; significado: string; valor: MontoConMoneda;
  alCambiar: (v: MontoConMoneda) => void; abierto: boolean; alAlternar: () => void;
  /** Qué parte del presupuesto es (0–1), si están en la misma moneda. */
  proporcion?: number | null;
}) => {
  const n = numero(valor.monto);
  const valido = Number.isFinite(n) && n > 0;
  const mover = (signo: 1 | -1) => {
    const base = valido ? n : 0;
    const nuevo = Math.max(0, Math.round((base + signo * paso(base || 10)) * 100) / 100);
    alCambiar({ ...valor, monto: nuevo.toFixed(2) });
  };

  return (
    <Desplegable id={id} abierto={abierto} alAlternar={alAlternar} clase='regla' cabeza={
      <span className='regla__cabeza'>
        <span className='regla__icono' aria-hidden='true'>
          <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
               strokeLinecap='round' strokeLinejoin='round'>{ICONOS[icono]}</svg>
        </span>
        <span className='regla__textos'>
          <span className='regla__titulo'>{titulo}</span>
          <span key={`${valor.monto}${valor.moneda}`} className={`regla__valor cifra ${valido ? "" : "regla__valor--falta"}`}>
            {valido ? formatearMonto(n, valor.moneda) : "Falta el monto"}
          </span>
          <span className='regla__significado'>{significado}</span>
          {proporcion != null && (
            <span className='regla__medidor' aria-label={`${Math.round(proporcion * 100)} % de tu presupuesto del mes`}>
              <svg className='regla__pista' viewBox='0 0 100 6' preserveAspectRatio='none' aria-hidden='true'>
                <rect className='regla__pista-fondo' width='100' height='6' rx='3' />
                <rect className='regla__barra' width={Math.min(100, Math.max(2, proporcion * 100))} height='6' rx='3' />
              </svg>
              <span className='regla__porcentaje'>{Math.round(proporcion * 100)} % de tu presupuesto</span>
            </span>
          )}
        </span>
      </span>
    }>
      <div className='regla__editor'>
        <label htmlFor={`${id}-monto`} className='sr-only'>{titulo}: monto</label>
        <div className='paso-a-paso'>
          <button type='button' className='paso-a-paso__boton' aria-label={`Bajar ${titulo.toLowerCase()}`} onClick={() => mover(-1)}>−</button>
          <input id={`${id}-monto`} className='campo-pildora campo-pildora--monto cifra paso-a-paso__campo' inputMode='decimal'
                 value={valor.monto} onChange={(e) => alCambiar({ ...valor, monto: e.target.value })} />
          <button type='button' className='paso-a-paso__boton' aria-label={`Subir ${titulo.toLowerCase()}`} onClick={() => mover(1)}>+</button>
        </div>
        <select className='campo-pildora' aria-label={`${titulo}: moneda`} value={valor.moneda}
                onChange={(e) => alCambiar({ ...valor, moneda: e.target.value })}>
          {MONEDAS.map((m) => <option key={m}>{m}</option>)}
        </select>
      </div>
    </Desplegable>
  );
};

// ─── Gastos fijos ────────────────────────────────────────────────────────────────────────────

const ETIQUETA_TIPO: Record<TipoDestino, string> = { ALIAS: "Alias", CBU: "CBU", CVU: "CVU", BELOTAG: "Belotag", EMAIL: "Mail" };
const AYUDA_TIPO: Record<TipoDestino, string> = {
  ALIAS: "p. ej. depto.palermo.alquiler", CBU: "22 dígitos", CVU: "22 dígitos", BELOTAG: "p. ej. $usuario", EMAIL: "p. ej. cobros@empresa.com",
};

export const TarjetaGasto = ({ indice, gasto, abierto, alAlternar, alCambiar, alCambiarDestino, alQuitar, enfocar }: {
  indice: number; gasto: GastoFijo; abierto: boolean; alAlternar: () => void;
  alCambiar: (cambio: Partial<GastoFijo>) => void;
  alCambiarDestino: (cambio: { direccion?: string; tipo?: TipoDestino }) => void;
  alQuitar: () => void; enfocar: boolean;
}) => {
  const [confirmarQuitar, setConfirmarQuitar] = useState(false);
  const id = `gasto-${indice}`;
  const nombre = nombreGasto(gasto.comercio);
  const tipo = (gasto.destino?.tipo ?? "ALIAS") as TipoDestino;
  const direccion = gasto.destino?.direccion?.trim() ?? "";
  const monto = numero(gasto.monto);

  return (
    <Desplegable id={id} abierto={abierto} alAlternar={alAlternar} clase={`gasto ${direccion ? "" : "gasto--sin-destino"}`} cabeza={
      <span className='gasto__cabeza'>
        <span className={`gasto__inicial gasto__inicial--p${gasto.prioridad}`} aria-hidden='true'>
          {(nombre || "?").charAt(0).toLocaleUpperCase("es")}
        </span>
        <span className='gasto__textos'>
          <span className='gasto__nombre'>{nombre ? nombre.charAt(0).toLocaleUpperCase("es") + nombre.slice(1) : "Gasto nuevo"}</span>
          <span className='gasto__destino'>
            {direccion ? `${ETIQUETA_TIPO[tipo]} · ${direccion}` : <><span className='gasto__punto' aria-hidden='true' />Falta a dónde pagar</>}
          </span>
        </span>
        <span className='gasto__derecha'>
          <span key={`${gasto.monto}${gasto.moneda}`} className='gasto__monto cifra'>
            <Bandera moneda={gasto.moneda} tamano={18} />
            {Number.isFinite(monto) && monto > 0 ? formatearMonto(monto, gasto.moneda) : "Sin monto"}
          </span>
          <span className={`gasto__prioridad ${gasto.prioridad <= 2 ? "gasto__prioridad--alta" : ""}`}>Prioridad {gasto.prioridad}</span>
        </span>
      </span>
    }>
      <div className='gasto__editor'>
        <label className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Qué es</span>
          <input className='campo-pildora' value={gasto.comercio} placeholder='p. ej. alquiler' autoFocus={enfocar}
                 onChange={(e) => alCambiar({ comercio: e.target.value })} />
        </label>
        <label className='campo-mandato'>
          <span className='campo-mandato__etiqueta'>Monto</span>
          <input className='campo-pildora cifra campo-pildora--monto' inputMode='decimal' value={gasto.monto}
                 onChange={(e) => alCambiar({ monto: e.target.value })} />
        </label>
        <label className='campo-mandato'>
          <span className='campo-mandato__etiqueta'>Moneda</span>
          <select className='campo-pildora' value={gasto.moneda} onChange={(e) => alCambiar({ moneda: e.target.value })}>
            {MONEDAS.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
        <div className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>Prioridad</span>
          <Segmentado etiqueta={`Prioridad de ${nombre || "este gasto"}`} opciones={[1, 2, 3, 4, 5] as const}
                      valor={gasto.prioridad as 1 | 2 | 3 | 4 | 5} alCambiar={(p) => alCambiar({ prioridad: p })} />
          <span className='campo-mandato__ayuda'>1 es lo primero que pago si no alcanza para todo.</span>
        </div>
        <div className='campo-mandato gasto__campo--ancho'>
          <span className='campo-mandato__etiqueta'>A dónde le pago</span>
          <Segmentado etiqueta={`Tipo de destino de ${nombre || "este gasto"}`} opciones={TIPOS_DESTINO}
                      valor={tipo} alCambiar={(t) => alCambiarDestino({ tipo: t })} texto={(t) => ETIQUETA_TIPO[t]} />
          <input className={`campo-pildora ${direccion ? "" : "campo-pildora--falta"}`} value={gasto.destino?.direccion ?? ""}
                 placeholder={AYUDA_TIPO[tipo]} aria-label={`Dirección de pago de ${nombre || "este gasto"}`} maxLength={100}
                 onChange={(e) => alCambiarDestino({ direccion: e.target.value })} />
          <span className='campo-mandato__ayuda'>
            {direccion ? "Solo le pago a esta dirección, nunca a la que traiga una factura."
              : "Mientras no tenga a dónde pagarse, no lo propongo."}
          </span>
        </div>
        <div className='gasto__pie'>
          {confirmarQuitar ? (
            <>
              <span className='campo-mandato__ayuda'>¿Quitar {nombre || "este gasto"} de tus reglas?</span>
              <button type='button' className='boton boton--contorno boton--chico gasto__quitar' onClick={alQuitar}>Sí, quitar</button>
              <button type='button' className='boton boton--fantasma boton--chico' onClick={() => setConfirmarQuitar(false)}>Cancelar</button>
            </>
          ) : (
            <button type='button' className='boton boton--fantasma boton--chico gasto__quitar' onClick={() => setConfirmarQuitar(true)}>
              Quitar gasto
            </button>
          )}
        </div>
      </div>
    </Desplegable>
  );
};

// ─── Porcentaje de cada cobro (impuestos) ────────────────────────────────────────────────────

export const TarjetaPorcentaje = ({ id, titulo, significado, valor, alCambiar, abierto, alAlternar }: {
  id: string; titulo: string; significado: string; valor: string; alCambiar: (v: string) => void;
  abierto: boolean; alAlternar: () => void;
}) => {
  const n = numero(valor);
  const valido = Number.isFinite(n) && n >= 0 && n <= 100;
  const mover = (signo: 1 | -1) => alCambiar(String(Math.min(100, Math.max(0, Math.round((valido ? n : 0) + signo)))));
  return (
    <Desplegable id={id} abierto={abierto} alAlternar={alAlternar} clase='regla' cabeza={
      <span className='regla__cabeza'>
        <span className='regla__icono' aria-hidden='true'>
          <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
               strokeLinecap='round' strokeLinejoin='round'><path d='M19 5L5 19' /><circle cx='7' cy='7' r='2.5' /><circle cx='17' cy='17' r='2.5' /></svg>
        </span>
        <span className='regla__textos'>
          <span className='regla__titulo'>{titulo}</span>
          <span key={valor} className={`regla__valor cifra ${valido ? "" : "regla__valor--falta"}`}>
            {valido ? `${valor.replace(".", ",")} % de cada cobro` : "Pon un número entre 0 y 100"}
          </span>
          <span className='regla__significado'>{significado}</span>
          {valido && (
            <span className='regla__medidor' aria-hidden='true'>
              <svg className='regla__pista' viewBox='0 0 100 6' preserveAspectRatio='none'>
                <rect className='regla__pista-fondo' width='100' height='6' rx='3' />
                <rect className='regla__barra regla__barra--marca' width={Math.max(2, n)} height='6' rx='3' />
              </svg>
              <span className='regla__porcentaje'>De cada USD 100 que te pagan, aparto USD {String(n).replace(".", ",")}</span>
            </span>
          )}
        </span>
      </span>
    }>
      <div className='regla__editor'>
        <label htmlFor={`${id}-valor`} className='sr-only'>{titulo}: porcentaje</label>
        <div className='paso-a-paso'>
          <button type='button' className='paso-a-paso__boton' aria-label='Un punto menos' onClick={() => mover(-1)}>−</button>
          <input id={`${id}-valor`} className='campo-pildora cifra paso-a-paso__campo' inputMode='decimal' value={valor}
                 onChange={(e) => alCambiar(e.target.value)} />
          <button type='button' className='paso-a-paso__boton' aria-label='Un punto más' onClick={() => mover(1)}>+</button>
        </div>
        <span className='paso-a-paso__unidad'>% de cada cobro</span>
      </div>
    </Desplegable>
  );
};

// ─── Elegir moneda local (chips) ─────────────────────────────────────────────────────────────

const MONEDAS_LOCALES: [string, string][] = [
  ["COP", "Colombia"], ["ARS", "Argentina"], ["BRL", "Brasil"], ["MXN", "México"],
  ["PEN", "Perú"], ["CLP", "Chile"], ["BOB", "Bolivia"],
];

export const ElegirMoneda = ({ etiqueta, valor, alCambiar }: { etiqueta: string; valor: string; alCambiar: (m: string) => void }) => (
  <div className='segmentado segmentado--monedas' role='radiogroup' aria-label={etiqueta}>
    {MONEDAS_LOCALES.map(([m, pais]) => (
      <button key={m} type='button' role='radio' aria-checked={m === valor}
              className={`segmentado__opcion ${m === valor ? "segmentado__opcion--activa" : ""}`} onClick={() => alCambiar(m)}>
        <Bandera moneda={m} />
        <span className='segmentado__codigo'>{m}</span>
        <span>{pais}</span>
      </button>
    ))}
  </div>
);
