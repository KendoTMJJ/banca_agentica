/** Espejo de backend/agentes/explicador.py: los números salen de datos reales; la IA solo redacta. */

import type { EstadoOperacion, TipoOperacion } from "../operacion/operacion.interface";

export interface Parte {
  operacion_id: string;
  tipo: TipoOperacion;
  etiqueta: string;
  monto: string;
  moneda: string;
  estado: EstadoOperacion;
}

export interface VisualReparto {
  tipo: "reparto";
  total: string;
  moneda: string;
  partes: Parte[];
  resto: string;
}

export interface Comparacion {
  limite: string;
  monto: string;
  moneda: string;
  veces: string | null;
  aproximado: boolean;
}

export interface VisualDecision {
  tipo: "decision";
  operacion_id: string;
  resultado: "auto" | "requiere_aprobacion" | "bloqueada" | "pendiente";
  regla: string | null;
  por_que: string;
  detalle: string | null;
  comparacion: Comparacion | null;
}

export interface VisualRango {
  tipo: "rango";
  operacion_id: string;
  minimo: string;
  maximo: string;
  elegido: string;
  razon: string;
}

export interface Paso {
  fecha: string;
  estado: string;
  quien: "agente" | "motor" | "persona" | "belo" | "sistema";
  texto: string;
}

export interface VisualLineaTiempo {
  tipo: "linea_tiempo";
  operacion_id: string;
  pasos: Paso[];
}

export interface Cambio {
  cuenta: string;
  moneda: string;
  cambio: string;
}

export interface VisualCambios {
  tipo: "cambios_por_cuenta";
  cambios: Cambio[];
}

export type Visual = VisualReparto | VisualDecision | VisualRango | VisualLineaTiempo | VisualCambios;

export interface Explicacion {
  titulo: string;
  resumen: string;
  frases: Record<string, string>;
  visuales: Visual[];
  fuente_frases: "plantilla" | "ia";
}
