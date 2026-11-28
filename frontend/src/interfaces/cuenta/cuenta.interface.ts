export interface Saldo {
  cuenta: string;
  moneda: string;
  disponible: string;
}

export interface Cotizacion {
  par: string;
  tasa: string;
  /** "api" | "respaldo" | "sin_metodo" | "invalida" */
  fuente: string;
  confiable: boolean;
  moneda_local: string;
}

export interface EventoBitacora {
  id: string;
  operacion_id: string;
  tipo: string;
  mensaje: string;
  fecha: string;
}

export interface Salud {
  estado: string;
  grafo_conectado: boolean;
}
