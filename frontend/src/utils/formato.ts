import { describirCuenta } from "../constants/estados";

/** Solo para MOSTRAR: los montos viajan como texto y el front nunca hace cuentas de dinero. */

const SIN_DECIMALES = new Set(["CLP", "COP"]);

export function formatearMonto(monto: string | number, moneda: string): string {
  const valor = Number(monto);
  if (!Number.isFinite(valor)) return `${moneda} ${monto}`;
  const decimales = SIN_DECIMALES.has(moneda) ? 0 : 2;
  const numero = new Intl.NumberFormat("es-AR", {
    minimumFractionDigits: decimales,
    maximumFractionDigits: decimales,
  }).format(valor);
  return `${moneda} ${numero}`;
}

/** Como formatearMonto, pero sin ",00" cuando el monto es entero ("USD 75"): para ilustraciones y títulos. */
export function formatearMontoCorto(monto: string | number, moneda: string): string {
  const valor = Number(monto);
  if (!Number.isFinite(valor)) return `${moneda} ${monto}`;
  const entero = Number.isInteger(valor) || SIN_DECIMALES.has(moneda);
  const numero = new Intl.NumberFormat("es-AR", {
    minimumFractionDigits: entero ? 0 : 2,
    maximumFractionDigits: entero ? 0 : 2,
  }).format(valor);
  return `${moneda} ${numero}`;
}

/**
 * "≈ USD 202,47": equivalente en dólares de un monto en moneda local, SOLO para mostrar
 * (DISENO.md: en ARS se muestra el equivalente en USD cuando hay cotización). No se usa para
 * decidir nada; por eso lleva "≈". `tasa` = unidades de moneda local por 1 USD.
 */
export function equivalenteEnUsd(monto: string, tasa: string): string | null {
  const valor = Number(monto);
  const porDolar = Number(tasa);
  if (!Number.isFinite(valor) || !Number.isFinite(porDolar) || porDolar <= 0) return null;
  return `≈ ${formatearMonto(valor / porDolar, "USD")}`;
}

export function formatearPorcentaje(valor: string | number): string {
  const numero = Number(valor);
  if (!Number.isFinite(numero)) return `${valor}%`;
  return `${new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 }).format(numero)}%`;
}

export function formatearHora(fecha: string): string {
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("es-AR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
}

export function formatearFecha(fecha: string): string {
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
}

/** "comercio:streaming_plus" → "streaming plus"; "cuenta_ars" → "ARS". */
export function nombreDestino(destino: string): string {
  if (destino.startsWith("comercio:")) return destino.slice(9).replaceAll("_", " ");
  if (destino.startsWith("alcancia:")) return "tu alcancía";
  const cuenta = describirCuenta(destino, "");
  if (cuenta.apartada) return cuenta.nombre;
  if (destino.startsWith("cuenta_")) return `cuenta en ${destino.slice(7).toUpperCase()}`;
  return destino.replaceAll("_", " ");
}
