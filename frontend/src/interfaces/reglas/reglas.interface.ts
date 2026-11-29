/** El mandato de la persona (GET/PUT /reglas). Se envía completo: lo que no se edita viaja igual. */

export interface MontoConMoneda {
  monto: string;
  moneda: string;
}

export const TIPOS_DESTINO = ["ALIAS", "CBU", "CVU", "BELOTAG", "EMAIL"] as const;
export type TipoDestino = (typeof TIPOS_DESTINO)[number];

/** A dónde se le paga en Belo. Sin destino, el agente no propone ese pago. */
export interface DestinoPago {
  direccion: string;
  tipo: TipoDestino;
}

export interface GastoFijo {
  comercio: string;
  monto: string;
  moneda: string;
  prioridad: number;
  /** null mientras la persona no eligió a dónde pagarlo. */
  destino?: DestinoPago | null;
  [extra: string]: unknown;
}

export type Importancia = "alta" | "media" | "baja";

/**
 * Una meta de la persona ("Viaje", "Invertir"), ligada a una alcancía de belo. En cada cobro el
 * agente de reparto propone cuánto poner en cada bolsillo con lo que sobra después de los gastos fijos.
 */
export interface Bolsillo {
  /** Lo asigna el backend a partir del nombre si llega vacío. */
  id: string;
  nombre: string;
  alcancia: string;
  meta_monto: string | null;
  /** null: la moneda de la alcancía. */
  meta_moneda: string | null;
  /** "AAAA-MM-DD" o null. */
  meta_fecha: string | null;
  importancia: Importancia;
}

export const MAX_BOLSILLOS = 6;

export interface Reglas {
  moneda_local: string;
  ingresos: {
    porcentaje_impuestos: string;
    /** Id de la alcancía de belo de los impuestos (la persona mueve la plata; el agente lo verifica). */
    alcancia_impuestos: string;
    bolsillos: Bolsillo[];
    [extra: string]: unknown;
  };
  pagos: {
    limite_sin_aprobacion: MontoConMoneda;
    presupuesto_mensual: MontoConMoneda;
    comercios_permitidos: string[];
    gastos_fijos: GastoFijo[];
    [extra: string]: unknown;
  };
  seguridad: {
    saldo_minimo: MontoConMoneda[];
    tope_diario_automatico: MontoConMoneda;
    [extra: string]: unknown;
  };
  [extra: string]: unknown;
}
