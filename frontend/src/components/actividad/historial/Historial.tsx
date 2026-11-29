import { useEffect, useMemo, useRef, useState } from "react";
import { useConsulta } from "../../../hooks/useConsulta";
import type { Alcancia } from "../../../interfaces/cuenta/cuenta.interface";
import type { Operacion } from "../../../interfaces/operacion/operacion.interface";
import type { DestinoPago } from "../../../interfaces/reglas/reglas.interface";
import { cuentaService } from "../../../services/cuenta.service";
import { flujosService } from "../../../services/flujos.service";
import { formatearMonto } from "../../../utils/formato";
import EventoMovimiento from "./Evento";
import {
  agruparPorDia, armarEventos, CATEGORIAS, ESTADOS_FILTRO, filtrar, nombreAlcancia, PERIODOS,
  type Categoria, type Evento, type Filtros, type GrupoEstado, type Periodo,
} from "./modelo";
import { useExplicaciones } from "./useExplicaciones";

interface Props {
  operaciones: Operacion[];
  alcancias: Alcancia[];
  destinos: Record<string, DestinoPago | null | undefined>;
  alCambiar: () => void;
}

const SIN_FILTROS: Filtros = { categoria: null, estado: null, texto: "", periodo: "todo" };

const Lupa = () => (
  <svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
       strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    <circle cx='11' cy='11' r='7' /><path d='M20 20l-3.5-3.5' />
  </svg>
);

/** "1 cobro" / "3 pagos". */
const contar = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`;

/**
 * El historial: todo lo que hizo el agente, como un feed de eventos agrupados por día.
 * Arriba, lo que espera a la persona (para que no se pierda) y los filtros; cada evento se abre
 * para ver qué pasó, qué hizo el agente, por qué, el resultado y qué sigue.
 */
const Historial = ({ operaciones, alcancias, destinos, alCambiar }: Props) => {
  const explicaciones = useExplicaciones(operaciones);
  const repartos = useConsulta(flujosService.repartosPendientes, 10000);
  const salud = useConsulta(cuentaService.salud, 60000);
  const [filtros, setFiltros] = useState<Filtros>(SIN_FILTROS);
  const [abiertos, setAbiertos] = useState<Set<string>>(new Set());

  const propuestas = useMemo(() => (repartos.datos ?? []).flatMap((f) => (f.reparto ? [f.reparto] : [])), [repartos.datos]);
  const eventos = useMemo(
    () => armarEventos(operaciones, explicaciones.datos ?? { porIngreso: {}, porOperacion: {} }, alcancias, propuestas),
    [operaciones, explicaciones.datos, alcancias, propuestas],
  );
  const visibles = useMemo(() => filtrar(eventos, filtros), [eventos, filtros]);
  const dias = agruparPorDia(visibles);
  const pendientes = eventos.filter((e) => e.estado === "accion");

  // Lo que llega mientras la página está abierta entra con un brillo corto
  const vistos = useRef<Set<string> | null>(null);
  const [nuevos, setNuevos] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!explicaciones.datos) return;
    const ids = eventos.map((e) => e.id);
    if (!vistos.current) { vistos.current = new Set(ids); return; }
    const recien = ids.filter((id) => !vistos.current!.has(id));
    if (!recien.length) return;
    recien.forEach((id) => vistos.current!.add(id));
    const id = window.setTimeout(() => setNuevos(new Set(recien)), 0);
    return () => window.clearTimeout(id);
  }, [eventos, explicaciones.datos]);

  const alternar = (id: string) => setAbiertos((previos) => {
    const s = new Set(previos);
    if (s.has(id)) s.delete(id); else s.add(id);
    return s;
  });

  /** Desde "Esperan por ti": abre el evento y lo trae a la vista. */
  const irAlEvento = (id: string) => {
    setFiltros(SIN_FILTROS);
    setAbiertos((previos) => new Set(previos).add(id));
    window.requestAnimationFrame(() => {
      const fila = document.getElementById(`fila-${id}`);
      const quieto = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      fila?.scrollIntoView({ behavior: quieto ? "auto" : "smooth", block: "center" });
      fila?.querySelector<HTMLButtonElement>(".evento__cabeza")?.focus({ preventScroll: true });
    });
  };

  const porCategoria = (c: Categoria) => eventos.filter((e) => e.categoria === c).length;
  const porEstado = (s: GrupoEstado) => eventos.filter((e) => e.estado === s).length;
  const categorias = CATEGORIAS.filter((c) => porCategoria(c.clave) > 0);
  const hayFiltros = filtros.categoria || filtros.estado || filtros.texto.trim() || filtros.periodo !== "todo";
  const cobros = porCategoria("cobro");
  const pagos = eventos.filter((e) => e.op?.tipo === "pago" && e.op.estado === "ejecutada").length;

  return (
    <div className='historial'>
      {/* ── Lo que espera a la persona: arriba, para que no se pierda ── */}
      {pendientes.length > 0 && (
        <section className='historial__pendientes' aria-labelledby='titulo-pendientes'>
          <h2 id='titulo-pendientes' className='historial__pendientes-titulo'>
            <span className='historial__pulso' aria-hidden='true' />
            {pendientes.length === 1 ? "1 cosa espera por ti" : `${pendientes.length} cosas esperan por ti`}
          </h2>
          <ul className='historial__pendientes-lista'>
            {pendientes.map((e) => (
              <li key={e.id}>
                <button type='button' className='pendiente' onClick={() => irAlEvento(e.id)}>
                  <span className='pendiente__titulo'>{e.titulo}</span>
                  <span className='pendiente__monto cifra'>
                    {e.op ? formatearMonto(e.op.monto, e.op.moneda)
                      : e.cobro?.propuesta ? `Sobraron ${formatearMonto(e.cobro.propuesta.sobrante, e.cobro.propuesta.moneda)}` : ""}
                  </span>
                  <span className='pendiente__que'>
                    {e.op?.estado === "requiere_aprobacion" ? "Necesita tu OK"
                      : e.op?.estado === "esperando_persona" ? "Muévelo a tu alcancía"
                      : e.op?.estado === "esperando_confirmacion" ? "Confírmalo en belo"
                      : "Decide qué guardo"}
                    <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.4'
                         strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'><path d='M9 5l7 7-7 7' /></svg>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* ── Resumen y filtros ── */}
      <section className='historial__panel' aria-labelledby='titulo-historial'>
        <div className='historial__cabecera'>
          <div>
            <h2 id='titulo-historial' className='historial__titulo'>Historial de movimientos</h2>
            <p className='historial__resumen' aria-live='polite'>
              {explicaciones.datos || operaciones.length === 0
                ? [contar(eventos.length - cobros, "movimiento", "movimientos"), contar(cobros, "cobro recibido", "cobros recibidos"),
                   contar(pagos, "pago hecho", "pagos hechos")].join(" · ")
                : "Leyendo lo que hizo el agente…"}
            </p>
          </div>
          <div className='historial__herramientas'>
            <label className='historial__buscar'>
              <Lupa />
              <span className='sr-only'>Buscar movimientos</span>
              <input type='search' value={filtros.texto} placeholder='Buscar: alquiler, USD 200…'
                     onChange={(ev) => setFiltros({ ...filtros, texto: ev.target.value })} />
            </label>
            <label className='historial__periodo'>
              <span className='sr-only'>Periodo</span>
              <select className='campo-pildora campo-pildora--chico' value={filtros.periodo}
                      onChange={(ev) => setFiltros({ ...filtros, periodo: ev.target.value as Periodo })}>
                {PERIODOS.map((p) => <option key={p.clave} value={p.clave}>{p.texto}</option>)}
              </select>
            </label>
          </div>
        </div>

        <div className='historial__filtros' role='group' aria-label='Filtrar por tipo'>
          <button type='button' className={`filtro ${!filtros.categoria ? "filtro--activo" : ""}`} aria-pressed={!filtros.categoria}
                  onClick={() => setFiltros({ ...filtros, categoria: null })}>
            Todos <span className='filtro__cuenta'>{eventos.length}</span>
          </button>
          {categorias.map((c) => (
            <button key={c.clave} type='button' className={`filtro ${filtros.categoria === c.clave ? "filtro--activo" : ""}`}
                    aria-pressed={filtros.categoria === c.clave}
                    onClick={() => setFiltros({ ...filtros, categoria: filtros.categoria === c.clave ? null : c.clave })}>
              <span className={`filtro__punto filtro__punto--${c.clave}`} aria-hidden='true' />
              {c.texto} <span className='filtro__cuenta'>{porCategoria(c.clave)}</span>
            </button>
          ))}
        </div>
        <div className='historial__filtros historial__filtros--estado' role='group' aria-label='Filtrar por estado'>
          {ESTADOS_FILTRO.filter((s) => porEstado(s.clave) > 0).map((s) => (
            <button key={s.clave} type='button' className={`filtro filtro--estado filtro--${s.clave} ${filtros.estado === s.clave ? "filtro--activo" : ""}`}
                    aria-pressed={filtros.estado === s.clave}
                    onClick={() => setFiltros({ ...filtros, estado: filtros.estado === s.clave ? null : s.clave })}>
              {s.texto} <span className='filtro__cuenta'>{porEstado(s.clave)}</span>
            </button>
          ))}
          {hayFiltros && (
            <button type='button' className='historial__limpiar' onClick={() => setFiltros(SIN_FILTROS)}>Limpiar filtros</button>
          )}
        </div>
      </section>

      {/* ── El feed ── */}
      <div className='historial__feed' aria-live='polite'>
        {explicaciones.error && !explicaciones.datos && <p className='aviso aviso--error'>{explicaciones.error}</p>}
        {eventos.length > 0 && visibles.length === 0 && (
          <div className='historial__vacio'>
            <p>Ningún movimiento coincide con estos filtros.</p>
            <button type='button' className='boton boton--contorno boton--chico' onClick={() => setFiltros(SIN_FILTROS)}>Limpiar filtros</button>
          </div>
        )}
        {dias.map((d) => (
          // La clave incluye los filtros: al cambiarlos, el grupo entra de nuevo con su animación
          <section key={`${d.dia}-${filtros.categoria}-${filtros.estado}-${filtros.periodo}`} className='historial__dia' aria-label={d.dia}>
            <h2 className='historial__dia-titulo'>{d.dia}</h2>
            <ol className='historial__lista'>
              {d.eventos.map((e: Evento) => (
                <EventoMovimiento key={e.id} evento={e} abierto={abiertos.has(e.id)} nuevo={nuevos.has(e.id)}
                                  alAlternar={() => alternar(e.id)} alCambiar={alCambiar}
                                  simulado={salud.datos?.belo_modo === "simulado"} destinos={destinos}
                                  alcanciaDe={(op) => nombreAlcancia(op, alcancias)} />
              ))}
            </ol>
          </section>
        ))}
      </div>
    </div>
  );
};

export default Historial;
