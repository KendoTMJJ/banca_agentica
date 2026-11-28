/** Espejo de backend/core/modelos.py. Los montos llegan como texto: nunca se hacen cuentas en el front. */

export type EstadoOperacion =
  | "propuesta"
  | "bloqueada"
  | "requiere_aprobacion"
  | "aprobada"
  | "rechazada"
  | "ejecutando"
  | "esperando_confirmacion"
  | "esperando_persona"
  | "ejecutada"
  | "fallida"
  | "desconocida";

export type TipoOperacion =
  | "separar_impuestos"
  | "ahorro_rendimiento"
  | "conversion"
  | "pago"
  | "congelar_tarjeta";

export type TipoDecision = "auto" | "requiere_aprobacion" | "bloqueada";

export interface Operacion {
  id: string;
  thread_id: string;
  agente: string;
  tipo: TipoOperacion;
  monto: string;
  moneda: string;
  moneda_destino: string | null;
  origen: string;
  destino: string;
  motivo: string;
  ingreso_id: string | null;
  estado: EstadoOperacion;
  decision: TipoDecision | null;
  regla_aplicada: string | null;
  explicacion: string | null;
  /** Lo que guardó el ejecutor: link para aprobar en Belo o la instrucción de la alcancía. */
  resultado: Record<string, unknown> | null;
  creado_en: string;
  decidido_en: string | null;
  ejecutado_en: string | null;
}

export interface DecisionPersona {
  aprobado_por?: string;
  comentario?: string;
}
