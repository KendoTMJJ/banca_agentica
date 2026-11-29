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

/** Propuesta de reparto del sobrante: cuánto guardar en la alcancía y cuánto dejar en la cuenta. */
export interface PropuestaReparto {
  ingreso_id: string;
  moneda: string;
  sobrante: string;
  /** Del sobrante, 0–100. */
  porcentaje_ahorro: string;
  ahorro: string;
  liquido: string;
  alcancia: string;
  /** Tasa anual que informa belo, p. ej. "5.00%". */
  rendimiento_alcancia: string | null;
  rendimiento_liquido: string | null;
  razon: string;
  fuente: "llm" | "respaldo" | "persona" | "anterior";
  ronda: number;
  pedidos: string[];
  max_rondas: number;
  contexto_mes: ContextoMes | null;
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
  | { accion: "ajustar"; porcentaje_ahorro: string }
  | { accion: "ajustar"; mensaje: string };
