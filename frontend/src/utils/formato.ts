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

export function formatearPorcentaje(valor: string | number): string {
  const numero = Number(valor);
  if (!Number.isFinite(numero)) return `${valor}%`;
  return `${new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 }).format(numero)}%`;
}

export function formatearHora(fecha: string): string {
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("es-AR", { hour: "2-digit", minute: "2-digit" }).format(d);
}

export function formatearFecha(fecha: string): string {
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(d);
}

/** "comercio:streaming_plus" → "streaming plus"; "cuenta_ars" → "ARS". */
export function nombreDestino(destino: string): string {
  if (destino.startsWith("comercio:")) return destino.slice(9).replaceAll("_", " ");
  if (destino.startsWith("alcancia:")) return "tu alcancía";
  if (destino.startsWith("cuenta_")) return `cuenta en ${destino.slice(7).toUpperCase()}`;
  return destino.replaceAll("_", " ");
}
