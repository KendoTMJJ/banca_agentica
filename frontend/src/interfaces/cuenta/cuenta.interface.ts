export interface Saldo {
  cuenta: string;
  moneda: string;
  disponible: string;
}

/** Un activo en la moneda local (GET /cotizaciones), como en la app de belo. */
export interface CotizacionActivo {
  activo: string;               // "USDT", "ARGt"…
  nombre: string;               // "Dólar digital"
  vendes: string | null;        // lo que recibes al vender 1
  compras: string | null;       // lo que pagas al comprar 1
  diferencia_pct: string | null; // el margen de belo entre comprar y vender
}

export interface Cotizaciones {
  moneda_local: string;
  token: string;                // cómo la llama belo: COLt, ARGt…
  /** "api" | "respaldo" */
  fuente: string;
  fecha: string;
  cotizaciones: CotizacionActivo[];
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
  /** "belo" = hay que iniciar sesión con Belo · "demo" = sin login (simulador). */
  auth_modo?: "belo" | "demo";
  /** Servidor de autorización de Belo y el recurso de sus tokens (para armar el login). */
  belo_auth_url?: string;
  belo_recurso?: string;
}

export interface Alcancia {
  id: string;
  nombre: string | null;
  moneda: string | null;
  saldo: string | null;
  rendimiento: string | null;
  /** Para qué la usa el mandato, si la usa. */
  uso: "impuestos" | "ahorro" | null;
  /** Nombre del bolsillo que la usa (uso "ahorro"). */
  bolsillo?: string | null;
}
