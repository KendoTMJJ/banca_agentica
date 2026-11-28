import type { Operacion } from "../interfaces/operacion/operacion.interface";

/**
 * Lectura segura de `operacion.resultado` (lo que guardó el ejecutor). Es un objeto libre que
 * viene de belo, así que cada campo se valida antes de mostrarlo. Solo para MOSTRAR.
 */

function texto(valor: unknown): string | null {
  return typeof valor === "string" && valor.trim() !== "" ? valor : null;
}

function objeto(valor: unknown): Record<string, unknown> | null {
  return valor && typeof valor === "object" && !Array.isArray(valor) ? (valor as Record<string, unknown>) : null;
}

export interface CotizacionBelo {
  montoDestino: string | null;
  monedaDestino: string | null;
  /** Tasa que aplicó belo (unidades de moneda destino por unidad de origen). En belo real puede faltar. */
  precio: string | null;
}

/** `resultado.cotizacion`: lo que devolvió belo al cotizar una conversión o un pago. */
export function cotizacionDeBelo(op: Operacion): CotizacionBelo | null {
  const c = objeto(op.resultado?.cotizacion);
  if (!c) return null;
  return {
    montoDestino: texto(c.monto_destino),
    monedaDestino: texto(c.moneda_destino),
    precio: texto(c.precio),
  };
}

/** "vence en 14 min" / "vence en 2 h" / "venció": a partir de `resultado.vence_aprobacion`. */
export function venceEn(op: Operacion, ahora = Date.now()): string | null {
  const vence = texto(op.resultado?.vence_aprobacion);
  if (!vence) return null;
  const ms = new Date(vence).getTime() - ahora;
  if (Number.isNaN(ms)) return null;
  if (ms <= 0) return "venció";
  const minutos = Math.ceil(ms / 60000);
  return minutos < 60 ? `vence en ${minutos} min` : `vence en ${Math.floor(minutos / 60)} h`;
}

/**
 * Cuánto falta para que venza la aprobación en belo, como fracción del tiempo total.
 * El total se mide desde que el agente la mandó a belo (ejecutado_en, si no decidido_en o creado_en).
 */
export function progresoVencimiento(op: Operacion, ahora = Date.now()): { restante: number; total: number } | null {
  const vence = new Date(texto(op.resultado?.vence_aprobacion) ?? "").getTime();
  const inicio = new Date(op.ejecutado_en ?? op.decidido_en ?? op.creado_en).getTime();
  if (Number.isNaN(vence) || Number.isNaN(inicio) || vence <= inicio) return null;
  return { restante: Math.max(vence - ahora, 0), total: vence - inicio };
}

/** Link para confirmar en belo: solo https (viene de la API, pero se valida igual). */
export function linkDeBelo(op: Operacion): string | null {
  const link = texto(op.resultado?.link);
  return link && link.startsWith("https://") ? link : null;
}

export interface InstruccionAlcancia {
  alcanciaNombre: string | null;
  monto: string | null;
  moneda: string | null;
  saldoAntes: string | null;
  texto: string | null;
}

/** `resultado.instruccion`: qué tiene que mover la persona a su alcancía (esperando_persona). */
export function instruccionAlcancia(op: Operacion): InstruccionAlcancia | null {
  const i = objeto(op.resultado?.instruccion);
  if (!i) return null;
  return {
    alcanciaNombre: texto(i.alcancia_nombre),
    monto: texto(i.monto),
    moneda: texto(i.moneda),
    saldoAntes: texto(i.saldo_antes),
    texto: texto(i.texto),
  };
}
