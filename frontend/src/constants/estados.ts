import type { EstadoOperacion, TipoOperacion } from "../interfaces/operacion/operacion.interface";

export type Tono = "neutro" | "hecho" | "espera" | "proceso" | "alerta";

interface InfoEstado {
  texto: string;
  icono: string;
  tono: Tono;
}

/** El color nunca es la única señal: siempre ícono + texto (fintech-dashboard-design). */
export const ESTADOS: Record<EstadoOperacion, InfoEstado> = {
  propuesta: { texto: "El agente lo está preparando", icono: "○", tono: "neutro" },
  requiere_aprobacion: { texto: "Espera tu aprobación", icono: "⏸", tono: "espera" },
  aprobada: { texto: "En proceso", icono: "↻", tono: "proceso" },
  ejecutando: { texto: "En proceso", icono: "↻", tono: "proceso" },
  esperando_confirmacion: { texto: "Confírmalo en Belo", icono: "⏸", tono: "espera" },
  esperando_persona: { texto: "Muévelo a tu alcancía", icono: "⏸", tono: "espera" },
  ejecutada: { texto: "Hecho", icono: "✓", tono: "hecho" },
  bloqueada: { texto: "Bloqueado por tu mandato", icono: "✕", tono: "alerta" },
  rechazada: { texto: "Lo rechazaste", icono: "–", tono: "neutro" },
  fallida: { texto: "No se realizó; no se movió dinero", icono: "!", tono: "alerta" },
  desconocida: { texto: "Verificando con Belo; no se repetirá", icono: "?", tono: "espera" },
};

export const TIPOS: Record<TipoOperacion, string> = {
  separar_impuestos: "Impuestos",
  ahorro_rendimiento: "Ahorro",
  conversion: "Conversión",
  pago: "Pago",
  congelar_tarjeta: "Tarjeta congelada",
};

/** Lo que todavía necesita a la persona: lo que la bandeja destaca. */
export const ESPERAN_A_LA_PERSONA: EstadoOperacion[] = [
  "requiere_aprobacion",
  "esperando_confirmacion",
  "esperando_persona",
];

export const NOMBRES_CUENTA: Record<string, string> = {
  USD: "Dólares",
  USDC: "Dólares (USDC)",
  ARS: "Pesos argentinos",
  BRL: "Reales",
  COP: "Pesos colombianos",
  PEN: "Soles",
  MXN: "Pesos mexicanos",
  CLP: "Pesos chilenos",
  BOB: "Bolivianos",
};
