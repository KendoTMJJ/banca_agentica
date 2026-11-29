/** Espejo de backend/api/flujos.py y agentes/reparto.py. Montos como texto: nunca se hacen cuentas en el front. */
import type { Operacion } from "../operacion/operacion.interface";

export type Espera = "persona" | "belo" | "reconciliacion";

/** Lo que el reparto tuvo en cuenta del mes (agentes/reparto.py · contexto_del_mes). */
export interface ContextoMes {
  dia_del_mes: number | null;
  ingresos_este_mes_usd: string | null;
  ingreso_promedio_mensual_usd: string | null;
  cobros_habituales_que_faltan: { cliente: string; atraso_promedio_dias: number | null }[];
  cobros_que_faltan_usd: string | null;
  gastos_fijos_sin_pagar: { comercio: string; dias_restantes: number | null }[];
}

/** Un bolsillo dentro de la propuesta: cómo viene su meta y cuánto se le propone poner. */
export interface AsignacionBolsillo {
  bolsillo: string;
  nombre: string;
  alcancia: string;
  importancia: "alta" | "media" | "baja";
  /** Propuesto, en la moneda del ingreso. */
  monto: string;
  /** "1500 USD para el 2027-03-01". */
  meta: string | null;
  /** % de la meta ya guardado (0–100). */
  avance: string | null;
  /** Para la meta, en la moneda del ingreso. */
  falta: string | null;
  sugerido_mensual: string | null;
  /** Lo que hay hoy en la alcancía, con su moneda ("300.00 USD"). */
  saldo: string | null;
  rendimiento: string | null;
}

/** Propuesta de reparto del sobrante: cuánto poner en cada bolsillo y cuánto dejar en la cuenta. */
export interface PropuestaReparto {
  ingreso_id: string;
  moneda: string;
  sobrante: string;
  asignaciones: AsignacionBolsillo[];
  liquido: string;
  rendimiento_liquido: string | null;
  razon: string;
  fuente: "llm" | "respaldo" | "persona" | "anterior";
  ronda: number;
  pedidos: string[];
  max_rondas: number;
  contexto_mes: ContextoMes | null;
  /** Derivados: total a bolsillos, % del sobrante y la alcancía del bolsillo con más plata. */
  ahorro: string;
  porcentaje_ahorro: string;
  alcancia: string | null;
}

export interface FlujoVista {
  thread_id: string;
  terminado: boolean;
  /** "ingresos" | "pagos" | "reparto" mientras está en pausa. */
  fase: string | null;
  esperando: Espera | "reanudar" | null;
  pendientes: { operacion: Operacion; espera: Espera }[];
  operaciones: Operacion[];
  plan: Record<string, unknown> | null;
  reparto: PropuestaReparto | null;
}

export type RespuestaReparto =
  | { accion: "aprobar" }
  | { accion: "rechazar" }
  | { accion: "ajustar"; montos: Record<string, string> }
  | { accion: "ajustar"; porcentaje_ahorro: string }
  | { accion: "ajustar"; mensaje: string };
