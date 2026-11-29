import type { Alcancia } from "../../../interfaces/cuenta/cuenta.interface";
import type {
  Explicacion, Paso, VisualCambios, VisualDecision, VisualLineaTiempo, VisualReparto,
} from "../../../interfaces/explicacion/explicacion.interface";
import type { PropuestaReparto } from "../../../interfaces/flujo/flujo.interface";
import type { EstadoOperacion, Operacion } from "../../../interfaces/operacion/operacion.interface";
import { agruparPorIngreso } from "../../../utils/agrupar";
import { nombreDestino } from "../../../utils/formato";
import { instruccionAlcancia } from "../../../utils/resultado";

/**
 * El historial como eventos: cada operación es un evento, y cada cobro también (es lo que las
 * originó). Todo sale de los datos de la API: operaciones, explicaciones y propuestas de reparto.
 * Aquí no se hacen cuentas de dinero: solo se ordena, se agrupa y se filtra.
 */

export type Categoria = "cobro" | "impuestos" | "ahorro" | "conversion" | "pago" | "tarjeta";
export type GrupoEstado = "accion" | "proceso" | "hecho" | "problema" | "cancelado";

export interface Evento {
  id: string;
  categoria: Categoria;
  estado: GrupoEstado;
  fecha: string;
  titulo: string;
  /** La explicación del agente en una frase. */
  frase: string | null;
  /** El cobro que lo originó ("Llegaron 1.000 USD de Estudio Norte"). */
  contexto: string | null;
  op: Operacion | null;
  decision: VisualDecision | null;
  pasos: Paso[];
  esFactura: boolean;
  /** Solo en los cobros. */
  cobro: { reparto: VisualReparto | null; cambios: VisualCambios | null; resumen: string; propuesta: PropuestaReparto | null } | null;
}

export const CATEGORIAS: { clave: Categoria; texto: string }[] = [
  { clave: "cobro", texto: "Cobros" },
  { clave: "impuestos", texto: "Impuestos" },
  { clave: "ahorro", texto: "Bolsillos" },
  { clave: "conversion", texto: "Conversiones" },
  { clave: "pago", texto: "Pagos" },
  { clave: "tarjeta", texto: "Tarjeta" },
];

export const ESTADOS_FILTRO: { clave: GrupoEstado; texto: string }[] = [
  { clave: "accion", texto: "Esperan por ti" },
  { clave: "proceso", texto: "En proceso" },
  { clave: "hecho", texto: "Hechos" },
  { clave: "problema", texto: "Con problemas" },
  { clave: "cancelado", texto: "Rechazados" },
];

const GRUPO: Record<EstadoOperacion, GrupoEstado> = {
  requiere_aprobacion: "accion",
  esperando_persona: "accion",
  esperando_confirmacion: "accion",
  propuesta: "proceso",
  aprobada: "proceso",
  ejecutando: "proceso",
  desconocida: "proceso",
  ejecutada: "hecho",
  fallida: "problema",
  bloqueada: "problema",
  rechazada: "cancelado",
};

export const grupoDeEstado = (estado: EstadoOperacion): GrupoEstado => GRUPO[estado] ?? "proceso";

const CATEGORIA_DE_TIPO: Record<Operacion["tipo"], Categoria> = {
  separar_impuestos: "impuestos",
  ahorro_rendimiento: "ahorro",
  conversion: "conversion",
  pago: "pago",
  congelar_tarjeta: "tarjeta",
};

/** Prefijo del thread_id de los pagos que nacen de una factura (agentes/facturas.py). */
export const HILO_FACTURA = "factura_";

const capital = (t: string) => t.charAt(0).toLocaleUpperCase("es") + t.slice(1);

/** "Impuestos" para la alcancía de destino de una operación, si se sabe cuál es. */
export function nombreAlcancia(op: Operacion, alcancias: Alcancia[]): string | null {
  const instruccion = instruccionAlcancia(op);
  if (instruccion?.alcanciaNombre) return instruccion.alcanciaNombre;
  const id = op.destino.startsWith("alcancia:") ? op.destino.slice(9) : op.destino;
  return alcancias.find((a) => a.id === id)?.nombre ?? null;
}

function tituloDe(op: Operacion, alcancias: Alcancia[]): string {
  const alcancia = nombreAlcancia(op, alcancias);
  switch (op.tipo) {
    case "separar_impuestos": return "Apartar impuestos";
    case "ahorro_rendimiento": return alcancia ? `Bolsillo «${alcancia}»` : "Poner en un bolsillo";
    case "conversion": return `Conversión de ${op.moneda} a ${op.moneda_destino ?? "tu moneda local"}`;
    case "pago": return `Pago de ${capital(nombreDestino(op.destino))}`;
    case "congelar_tarjeta": return "Congelar tu tarjeta";
    default: return capital(nombreDestino(op.destino));
  }
}

/** Las explicaciones que llegaron, indexadas para armar los eventos. */
export interface Explicaciones {
  porIngreso: Record<string, Explicacion>;
  porOperacion: Record<string, Explicacion>;
}

/** Arma todos los eventos: los cobros y sus operaciones, y los pagos de facturas. */
export function armarEventos(ops: Operacion[], ex: Explicaciones, alcancias: Alcancia[],
                             propuestas: PropuestaReparto[]): Evento[] {
  const eventos: Evento[] = [];
  const decisiones: Record<string, VisualDecision> = {};
  const pasos: Record<string, Paso[]> = {};
  const frases: Record<string, string> = {};
  const contextos: Record<string, string> = {};

  const indexar = (e: Explicacion, contexto: string | null) => {
    for (const v of e.visuales) {
      if (v.tipo === "decision") decisiones[v.operacion_id] = v;
      if (v.tipo === "linea_tiempo") pasos[(v as VisualLineaTiempo).operacion_id] = v.pasos;
    }
    for (const [id, f] of Object.entries(e.frases)) {
      frases[id] = f;
      if (contexto) contextos[id] = contexto;
    }
  };
  for (const e of Object.values(ex.porIngreso)) indexar(e, e.titulo);
  for (const e of Object.values(ex.porOperacion)) indexar(e, null);

  // Un evento por cobro (el título y el reparto vienen de su explicación)
  for (const g of agruparPorIngreso(ops)) {
    const e = ex.porIngreso[g.ingresoId];
    if (!e) continue;
    const primera = g.operaciones.reduce((min, o) => (!min || o.creado_en < min ? o.creado_en : min), "");
    const propuesta = propuestas.find((p) => p.ingreso_id === g.ingresoId) ?? null;
    eventos.push({
      id: `cobro_${g.ingresoId}`,
      categoria: "cobro",
      estado: propuesta ? "accion" : "hecho",
      fecha: primera,
      titulo: e.titulo,
      frase: e.resumen,
      contexto: null,
      op: null,
      decision: null,
      pasos: [],
      esFactura: false,
      cobro: {
        reparto: (e.visuales.find((v) => v.tipo === "reparto") as VisualReparto | undefined) ?? null,
        cambios: (e.visuales.find((v) => v.tipo === "cambios_por_cuenta") as VisualCambios | undefined) ?? null,
        resumen: e.resumen,
        propuesta,
      },
    });
  }

  for (const op of ops) {
    eventos.push({
      id: op.id,
      categoria: CATEGORIA_DE_TIPO[op.tipo] ?? "pago",
      estado: grupoDeEstado(op.estado),
      fecha: op.creado_en,
      titulo: tituloDe(op, alcancias),
      frase: frases[op.id] ?? op.explicacion ?? null,
      contexto: contextos[op.id] ?? null,
      op,
      decision: decisiones[op.id] ?? null,
      pasos: pasos[op.id] ?? [],
      esFactura: op.thread_id.startsWith(HILO_FACTURA),
      cobro: null,
    });
  }
  // Lo más reciente arriba; dentro de un mismo instante, el cobro antes que lo que originó
  return eventos.sort((a, b) => b.fecha.localeCompare(a.fecha) || (a.categoria === "cobro" ? -1 : b.categoria === "cobro" ? 1 : 0));
}

// ─── Filtros ──────────────────────────────────────────────────────────────────────────────────

export type Periodo = "todo" | "hoy" | "semana" | "mes";

export const PERIODOS: { clave: Periodo; texto: string }[] = [
  { clave: "todo", texto: "Todo" },
  { clave: "hoy", texto: "Hoy" },
  { clave: "semana", texto: "Últimos 7 días" },
  { clave: "mes", texto: "Este mes" },
];

function dentroDelPeriodo(fecha: string, periodo: Periodo, ahora: Date): boolean {
  if (periodo === "todo") return true;
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return true;
  if (periodo === "hoy") return d.toDateString() === ahora.toDateString();
  if (periodo === "mes") return d.getFullYear() === ahora.getFullYear() && d.getMonth() === ahora.getMonth();
  const hace = new Date(ahora);
  hace.setHours(0, 0, 0, 0);
  hace.setDate(hace.getDate() - 6);
  return d >= hace;
}

const sinAcentos = (t: string) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLocaleLowerCase("es");

export interface Filtros {
  categoria: Categoria | null;
  estado: GrupoEstado | null;
  texto: string;
  periodo: Periodo;
}

export function filtrar(eventos: Evento[], f: Filtros, ahora = new Date()): Evento[] {
  const buscado = sinAcentos(f.texto.trim());
  return eventos.filter((e) => {
    if (f.categoria && e.categoria !== f.categoria) return false;
    if (f.estado && e.estado !== f.estado) return false;
    if (!dentroDelPeriodo(e.fecha, f.periodo, ahora)) return false;
    if (!buscado) return true;
    const texto = [e.titulo, e.frase, e.contexto, e.op?.motivo, e.op?.monto, e.op?.moneda, e.op && nombreDestino(e.op.destino)]
      .filter(Boolean).join(" ");
    return sinAcentos(texto).includes(buscado);
  });
}

/** "Hoy", "Ayer" o "jueves 26 de noviembre". */
export function nombreDelDia(fecha: string, ahora = new Date()): string {
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return "Sin fecha";
  const dias = Math.round((new Date(ahora).setHours(0, 0, 0, 0) - new Date(fecha).setHours(0, 0, 0, 0)) / 86400000);
  if (dias === 0) return "Hoy";
  if (dias === 1) return "Ayer";
  return capital(new Intl.DateTimeFormat("es-AR", { weekday: "long", day: "numeric", month: "long" }).format(d));
}

export function agruparPorDia(eventos: Evento[]): { dia: string; eventos: Evento[] }[] {
  const grupos: { dia: string; eventos: Evento[] }[] = [];
  for (const e of eventos) {
    const dia = nombreDelDia(e.fecha);
    const ultimo = grupos[grupos.length - 1];
    if (ultimo && ultimo.dia === dia) ultimo.eventos.push(e);
    else grupos.push({ dia, eventos: [e] });
  }
  return grupos;
}
