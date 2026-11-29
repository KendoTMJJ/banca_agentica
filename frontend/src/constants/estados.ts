import type { EstadoOperacion, TipoOperacion } from "../interfaces/operacion/operacion.interface";

export type Tono = "neutro" | "hecho" | "espera" | "proceso" | "alerta";

/** Clave del ícono SVG de trazo que dibuja EstadoBadge (DISENO.md · EstadoBadge). */
export type IconoEstado = "check" | "pausa" | "flechas" | "reloj" | "abajo" | "x" | "alerta" | "menos" | "circulo";

interface InfoEstado {
  texto: string;
  icono: IconoEstado;
  tono: Tono;
}

/**
 * El color nunca es la única señal: siempre ícono + texto. Los textos y tonos de los estados que
 * aparecen en actividad.dc.html siguen la maqueta; el resto mantiene su texto anterior.
 */
export const ESTADOS: Record<EstadoOperacion, InfoEstado> = {
  propuesta: { texto: "El agente lo está preparando", icono: "circulo", tono: "neutro" },
  requiere_aprobacion: { texto: "Espera tu OK", icono: "pausa", tono: "espera" },
  aprobada: { texto: "En proceso", icono: "flechas", tono: "proceso" },
  ejecutando: { texto: "En proceso", icono: "flechas", tono: "proceso" },
  esperando_confirmacion: { texto: "Confírmalo en belo", icono: "flechas", tono: "proceso" },
  esperando_persona: { texto: "Te toca moverlo", icono: "abajo", tono: "espera" },
  ejecutada: { texto: "Hecho", icono: "check", tono: "hecho" },
  bloqueada: { texto: "Frenado por tus reglas", icono: "x", tono: "alerta" },
  rechazada: { texto: "Lo rechazaste", icono: "menos", tono: "neutro" },
  fallida: { texto: "No se realizó; no se movió dinero", icono: "alerta", tono: "alerta" },
  desconocida: { texto: "Verificando con belo", icono: "reloj", tono: "neutro" },
};

export const TIPOS: Record<TipoOperacion, string> = {
  separar_impuestos: "Impuestos",
  ahorro_rendimiento: "Bolsillo",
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

/** Cuentas cuyo dinero ya tiene destino: no se usan para pagos. */
const CUENTAS_APARTADAS: Record<string, string> = {
  reserva_impuestos: "Reserva de impuestos",
  rendimiento_usdc: "Ahorro con rendimiento",
};

/**
 * El nombre se decide por la CUENTA, no por la moneda: "cuenta_usd" y "reserva_impuestos"
 * son ambas USD y antes se mostraban las dos como "Dólares".
 */
export function describirCuenta(cuenta: string, moneda: string): { nombre: string; apartada: boolean } {
  if (CUENTAS_APARTADAS[cuenta]) return { nombre: CUENTAS_APARTADAS[cuenta], apartada: true };
  if (cuenta.startsWith("alcancia")) return { nombre: "Tu alcancía", apartada: true };
  return { nombre: NOMBRES_CUENTA[moneda] ?? moneda, apartada: false };
}
