import { useCallback } from "react";
import { useConsulta } from "../../../hooks/useConsulta";
import type { Explicacion } from "../../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../../interfaces/operacion/operacion.interface";
import { explicacionesService } from "../../../services/explicaciones.service";
import { agruparPorIngreso } from "../../../utils/agrupar";
import { HILO_FACTURA, type Explicaciones } from "./modelo";

/** Cuántos cobros y pagos de facturas recientes se explican (cada uno es un pedido a la API). */
const MAX_COBROS = 12;
const MAX_FACTURAS = 20;

/**
 * Las explicaciones del agente para lo que muestra el historial: una por cobro (trae la frase de
 * cada operación, su regla y su línea de tiempo) y una por cada pago de factura.
 * Un pedido que falla no tira el resto: ese evento se muestra con el motivo de la operación.
 */
export function useExplicaciones(ops: Operacion[]) {
  const ingresos = agruparPorIngreso(ops).slice(0, MAX_COBROS).map((g) => g.ingresoId);
  const facturas = ops.filter((o) => o.thread_id.startsWith(HILO_FACTURA)).slice(0, MAX_FACTURAS).map((o) => o.id);
  // La clave cambia solo si cambian los ids: así no se vuelve a pedir todo en cada refresco
  const clave = `${ingresos.join(",")}|${facturas.join(",")}`;

  const pedir = useCallback(async (): Promise<Explicaciones> => {
    const [deIngresos, deFacturas] = clave.split("|").map((parte) => parte.split(",").filter(Boolean));
    const resultado: Explicaciones = { porIngreso: {}, porOperacion: {} };
    const guardar = (destino: Record<string, Explicacion>, id: string) => (e: Explicacion) => { destino[id] = e; };
    await Promise.all([
      ...deIngresos.map((id) => explicacionesService.deIngreso(id).then(guardar(resultado.porIngreso, id)).catch(() => undefined)),
      ...deFacturas.map((id) => explicacionesService.deOperacion(id).then(guardar(resultado.porOperacion, id)).catch(() => undefined)),
    ]);
    return resultado;
  }, [clave]);

  return useConsulta(pedir, 15000, "No pude cargar las explicaciones del agente.");
}
