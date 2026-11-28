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
  /** "mcp" = Belo real (lo hace la persona en la app) · "simulado" = la demo lo dispara. */
  belo_modo?: "mcp" | "simulado";
  historial_semilla?: boolean;
}

export interface Alcancia {
  id: string;
  nombre: string | null;
  moneda: string | null;
  saldo: string | null;
  rendimiento: string | null;
  /** Para qué la usa el mandato, si la usa. */
  uso: "impuestos" | "ahorro" | null;
}
