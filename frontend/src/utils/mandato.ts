import type { Alcancia } from "../interfaces/cuenta/cuenta.interface";
import type { Reglas } from "../interfaces/reglas/reglas.interface";
import { formatearMontoCorto as formatearMonto, formatearPorcentaje } from "./formato";

/** "alquiler" / "streaming_plus" → "alquiler" / "streaming plus". */
export function nombreGasto(comercio: string): string {
  return comercio.replaceAll("_", " ").trim();
}

/** El mandato en palabras, como lo leería la persona. Se actualiza con el borrador. */
export function enPalabras(r: Reglas, alcancias: Alcancia[]): string[] {
  const p = r.pagos;
  const colchon = r.seguridad.saldo_minimo[0];
  const nombre = (id: string) => alcancias.find((a) => a.id === id)?.nombre ?? `la alcancía ${id}`;
  return [
    `Aparta el ${formatearPorcentaje(r.ingresos.porcentaje_impuestos)} de cada cobro para impuestos, en «${nombre(r.ingresos.alcancia_impuestos)}».`,
    `Lo que sobre después de los gastos fijos, propónme cuánto guardar en «${nombre(r.ingresos.alcancia_ahorro)}».`,
    `Los pagos de más de ${formatearMonto(p.limite_sin_aprobacion.monto, p.limite_sin_aprobacion.moneda)} me los preguntas.`,
    `No gastes más de ${formatearMonto(p.presupuesto_mensual.monto, p.presupuesto_mensual.moneda)} al mes.`,
    ...(colchon ? [`Nunca me dejes con menos de ${formatearMonto(colchon.monto, colchon.moneda)}.`] : []),
    `Los pagos automáticos no pasan de ${formatearMonto(r.seguridad.tope_diario_automatico.monto, r.seguridad.tope_diario_automatico.moneda)} por día.`,
    `Mis gastos fijos: ${p.gastos_fijos.map((g) => nombreGasto(g.comercio)).filter(Boolean).join(", ") || "ninguno"}.`,
  ];
}

/**
 * Lo que se manda a la API (guardar o simular): un destino sin dirección pasa a null (el agente no
 * propone ese pago) y todo gasto fijo queda entre los comercios permitidos.
 */
export function prepararMandato(r: Reglas): Reglas {
  const copia = structuredClone(r);
  copia.pagos.gastos_fijos = copia.pagos.gastos_fijos.map((g) => ({
    ...g,
    destino: g.destino?.direccion?.trim() ? { ...g.destino, direccion: g.destino.direccion.trim() } : null,
  }));
  const comercios = new Set([...copia.pagos.comercios_permitidos, ...copia.pagos.gastos_fijos.map((g) => g.comercio)]);
  copia.pagos.comercios_permitidos = [...comercios].filter(Boolean);
  return copia;
}

/** Las dos alcancías del mandato tienen que ser distintas (el backend lo valida igual). */
export function alcanciasRepetidas(r: Reglas): boolean {
  return Boolean(r.ingresos.alcancia_impuestos) && r.ingresos.alcancia_impuestos === r.ingresos.alcancia_ahorro;
}
