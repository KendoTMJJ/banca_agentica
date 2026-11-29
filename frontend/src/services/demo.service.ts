import type { IngresoDemo, ModoFalla, RespuestaIngreso, ResultadoRevision } from "../interfaces/demo/demo.interface";
import api from "./api";

/** Disparadores de la demo: lo que en la realidad hace una persona (depositar, aprobar en Belo…). */
export const demoService = {
  ingreso: async (ingreso: IngresoDemo): Promise<RespuestaIngreso> => {
    const { data } = await api.post<RespuestaIngreso>("/demo/ingreso", ingreso);
    return data;
  },
  revisarIngresos: async (): Promise<ResultadoRevision> => {
    const { data } = await api.post<ResultadoRevision>("/ingresos/revisar");
    return data;
  },
  aprobarEnBelo: async (idTransaccion: string, aprobar: boolean): Promise<void> => {
    await api.post(`/demo/belo/aprobar/${idTransaccion}`, { aprobar });
  },
  moverAAlcancia: async (alcanciaId: string, monto: string): Promise<void> => {
    await api.post("/demo/belo/alcancia", { alcancia_id: alcanciaId, monto });
  },
  /** Revisa en Belo lo que espera a la persona (confirmaciones y alcancías) y sigue el flujo. */
  verificar: async (): Promise<{ cerradas: unknown[]; pendientes: number; belo_respondio: boolean }> => {
    const { data } = await api.post("/verificacion");
    return data;
  },
  fallas: async (modo: ModoFalla): Promise<void> => {
    await api.post("/demo/fallas", { modo });
  },
  reiniciar: async (): Promise<{ ok: boolean; flujos_borrados: number; saldos_reiniciados: boolean }> => {
    const { data } = await api.post("/demo/reiniciar");
    return data;
  },
};
