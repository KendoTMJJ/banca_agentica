import type { Alcancia } from "../interfaces/cuenta/cuenta.interface";
import type { Bolsillo, Obligacion, Reglas } from "../interfaces/reglas/reglas.interface";
import { formatearMontoCorto as formatearMonto, formatearPorcentaje } from "./formato";

/** "alquiler" / "streaming_plus" → "alquiler" / "streaming plus". */
export function nombreGasto(comercio: string): string {
  return comercio.replaceAll("_", " ").trim();
}

/** "Viaje (meta 1.500 USD)" — cómo se nombra un bolsillo en una frase. */
export function bolsilloEnPalabras(b: Bolsillo, alcancias: Alcancia[]): string {
  const nombre = b.nombre.trim() || "un bolsillo sin nombre";
  const moneda = b.meta_moneda || alcancias.find((a) => a.id === b.alcancia)?.moneda || "";
  const meta = b.meta_monto && Number(b.meta_monto) > 0 && moneda ? ` (meta ${formatearMonto(b.meta_monto, moneda)})` : "";
  return `«${nombre}»${meta}`;
}

/** El mandato en palabras, como lo leería la persona. Se actualiza con el borrador. */
export function enPalabras(r: Reglas, alcancias: Alcancia[]): string[] {
  const p = r.pagos;
  const colchon = r.seguridad.saldo_minimo[0];
  const nombre = (id: string) => alcancias.find((a) => a.id === id)?.nombre ?? `la alcancía ${id}`;
  const bolsillos = r.ingresos.bolsillos ?? [];
  const obligaciones = r.ingresos.obligaciones ?? [];
  return [
    ...obligaciones.map((o: Obligacion) =>
      `Aparta el ${formatearPorcentaje(o.porcentaje || "0")} de cada cobro para «${o.nombre.trim() || "una obligación"}», en «${nombre(o.alcancia)}».`),
    bolsillos.length > 0
      ? `Con lo que sobre después de los gastos fijos, propónme cuánto poner en ${bolsillos.map((b) => bolsilloEnPalabras(b, alcancias)).join(", ")}.`
      : "Lo que sobre después de los gastos fijos, déjalo en mi cuenta.",
    `Los pagos de más de ${formatearMonto(p.limite_sin_aprobacion.monto, p.limite_sin_aprobacion.moneda)} me los preguntas.`,
    `No gastes más de ${formatearMonto(p.presupuesto_mensual.monto, p.presupuesto_mensual.moneda)} al mes.`,
    ...(colchon ? [`Nunca me dejes con menos de ${formatearMonto(colchon.monto, colchon.moneda)}.`] : []),
    `Los pagos automáticos no pasan de ${formatearMonto(r.seguridad.tope_diario_automatico.monto, r.seguridad.tope_diario_automatico.moneda)} por día.`,
    `Mis gastos fijos: ${p.gastos_fijos.map((g) => nombreGasto(g.comercio)).filter(Boolean).join(", ") || "ninguno"}.`,
  ];
}

/**
 * Lo que se manda a la API (guardar o simular): un destino sin dirección pasa a null (el agente no
 * propone ese pago), todo gasto fijo queda entre los comercios permitidos y una meta vacía, a null.
 */
export function prepararMandato(r: Reglas): Reglas {
  const copia = structuredClone(r);
  copia.pagos.gastos_fijos = copia.pagos.gastos_fijos.map((g) => ({
    ...g,
    destino: g.destino?.direccion?.trim() ? { ...g.destino, direccion: g.destino.direccion.trim() } : null,
  }));
  const comercios = new Set([...copia.pagos.comercios_permitidos, ...copia.pagos.gastos_fijos.map((g) => g.comercio)]);
  copia.pagos.comercios_permitidos = [...comercios].filter(Boolean);
  copia.ingresos.obligaciones = (copia.ingresos.obligaciones ?? []).map((o) => ({
    ...o, nombre: o.nombre.trim(), porcentaje: String(o.porcentaje).trim().replace(",", "."),
  }));
  copia.ingresos.bolsillos = (copia.ingresos.bolsillos ?? []).map((b) => {
    const monto = b.meta_monto?.trim().replace(",", ".") || null;
    return {
      ...b,
      nombre: b.nombre.trim(),
      meta_monto: monto,
      meta_moneda: monto ? b.meta_moneda || null : null,
      meta_fecha: monto ? b.meta_fecha || null : null,
    };
  });
  return copia;
}

/** Las alcancías de todos los apartados (obligaciones y bolsillos), en orden. */
export function alcanciasDeApartados(r: Reglas): string[] {
  return [...(r.ingresos.obligaciones ?? []).map((o) => o.alcancia), ...(r.ingresos.bolsillos ?? []).map((b) => b.alcancia)]
    .filter(Boolean);
}

/** Cada apartado va a su propia alcancía (el backend lo valida igual). */
export function alcanciasRepetidas(r: Reglas): boolean {
  const ids = alcanciasDeApartados(r);
  return new Set(ids).size !== ids.length;
}

/** Qué le falta a los apartados para poder guardarse (null si están bien). */
export function problemaApartados(r: Reglas): string | null {
  const obligaciones = r.ingresos.obligaciones ?? [];
  const bolsillos = r.ingresos.bolsillos ?? [];
  const pct = (o: Obligacion) => Number(String(o.porcentaje).replace(",", "."));
  if ([...obligaciones, ...bolsillos].some((x) => !x.nombre.trim())) return "Ponle nombre a cada apartado.";
  if ([...obligaciones, ...bolsillos].some((x) => !x.alcancia)) return "Elige una alcancía de belo para cada apartado.";
  if (obligaciones.some((o) => !(pct(o) > 0 && pct(o) <= 100))) return "Cada obligación lleva un porcentaje mayor que 0 y hasta 100.";
  if (obligaciones.reduce((s, o) => s + pct(o), 0) > 100) return "Entre todas tus obligaciones no pueden pasar el 100% de un cobro.";
  if (alcanciasRepetidas(r)) return "Cada apartado va a su propia alcancía: no repitas ninguna.";
  if (bolsillos.some((b) => b.meta_monto?.trim() && !(Number(b.meta_monto.replace(",", ".")) > 0))) {
    return "Revisa las metas: el monto tiene que ser un número mayor que cero.";
  }
  return null;
}
