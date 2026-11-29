/** Espejo de backend/agentes/facturas.py. Montos como texto: nunca se hacen cuentas en el front. */
import type { EstadoOperacion } from "../operacion/operacion.interface";

export type TipoImagen = "image/png" | "image/jpeg" | "image/webp" | "application/pdf";

/** POST /facturas: texto o imagen (base64), o comercio + monto a mano. */
export interface FacturaEntrada {
  texto?: string;
  imagen_base64?: string;
  tipo_imagen?: TipoImagen;
  comercio?: string;
  monto?: string;
  moneda?: string;
  /** "AAAA-MM-DD". */
  vencimiento?: string;
}

/** Lo que encontró el agente: monto, lo habitual, si es inusual, si ya estaba pagada, y el pago. */
export interface AnalisisFactura {
  id: string | null;
  fecha: string | null;
  comercio: string;
  monto: string;
  moneda: string;
  vencimiento: string | null;
  dias_para_vencer: number | null;
  referencia: string | null;
  monto_mandato: string;
  /** Promedio de lo pagado a ese destino. */
  habitual: string | null;
  pagos_previos: number;
  /** Contra lo habitual (o el mandato si no hay historial). */
  variacion_pct: string | null;
  inusual: boolean;
  /** "el 01/11 por tu cuenta en Belo" / "con el agente (o está en curso)". */
  ya_pagado: string | null;
  destino_distinto: boolean;
  explicacion: string;
  fuente_lectura: "llm" | "manual";
  fuente_explicacion: "llm" | "plantilla";
  operacion_id: string | null;
  estado_operacion: EstadoOperacion | null;
  regla_aplicada: string | null;
}
