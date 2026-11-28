/** Espejo de backend/agentes/simulador_mandato.py. Montos como texto: nunca se hacen cuentas en el front. */

export type Escenario = "normal" | "menos_ingresos" | "gasto_extra" | "cobro_atrasado";

export interface ResultadoEscenario {
  escenario: Escenario;
  titulo: string;
  ingresos_usd: string;
  impuestos_usd: string;
  gastos_fijos_usd: string;
  extra_usd: string;
  colchon_usd: string;
  /** Lo que queda para el reparto (puede ser negativo). */
  sobrante_usd: string;
  /** Cubre impuestos, gastos y colchón. */
  alcanza: boolean;
  /** Primer día en que los gastos superan lo cobrado hasta ese día. */
  dia_sin_saldo: number | null;
  gastos_que_piden_aprobacion: string[];
  supera_presupuesto: boolean;
}

export interface Simulacion {
  escenarios: ResultadoEscenario[];
  explicacion: string;
  sugerencias: string[];
  fuente_explicacion: "llm" | "plantilla";
  /** De dónde salen los cobros: el historial de la persona o un mes de referencia. */
  base: "historial" | "referencia";
  id: string | null;
  fecha: string | null;
}
