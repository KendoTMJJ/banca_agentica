import type { Operacion } from "../interfaces/operacion/operacion.interface";

export interface GrupoIngreso {
  ingresoId: string;
  operaciones: Operacion[];
  ultimaFecha: string;
}

/**
 * Agrupa las operaciones por el cobro que las originó. Los pagos no llevan ingreso_id, pero corren
 * en el flujo del ingreso (thread_id "ingreso_<id>"), así que se agrupan por ahí.
 */
export function agruparPorIngreso(operaciones: Operacion[]): GrupoIngreso[] {
  const grupos = new Map<string, Operacion[]>();
  for (const op of operaciones) {
    const id = op.ingreso_id ?? (op.thread_id.startsWith("ingreso_") ? op.thread_id.slice(8) : null);
    if (!id) continue;
    grupos.set(id, [...(grupos.get(id) ?? []), op]);
  }
  return [...grupos.entries()]
    .map(([ingresoId, ops]) => ({
      ingresoId,
      operaciones: ops,
      ultimaFecha: ops.reduce((max, o) => (o.creado_en > max ? o.creado_en : max), ""),
    }))
    .sort((a, b) => b.ultimaFecha.localeCompare(a.ultimaFecha));
}
