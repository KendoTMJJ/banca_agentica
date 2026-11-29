import type { FlujoVista, RespuestaReparto } from "../interfaces/flujo/flujo.interface";
import api from "./api";
import { operacionesService } from "./operaciones.service";

/** Cuántos cobros recientes se revisan buscando una propuesta de reparto sin responder. */
const COBROS_A_REVISAR = 3;

/** Estado de un flujo de agentes (thread_id = "ingreso_<id>") y la respuesta a la propuesta de reparto. */
export const flujosService = {
  ver: async (threadId: string): Promise<FlujoVista> => {
    const { data } = await api.get<FlujoVista>(`/flujos/${threadId}`);
    return data;
  },
  /** 409: ya se decidió (o el flujo no espera esa respuesta). 422: pedido inválido. */
  responderReparto: async (threadId: string, respuesta: RespuestaReparto): Promise<FlujoVista> => {
    const { data } = await api.post<FlujoVista>(`/flujos/${threadId}/reparto`, respuesta);
    return data;
  },
  /**
   * Flujos en pausa esperando la respuesta al reparto (fase "reparto"), el más reciente primero.
   * La API no lista flujos: se toman los thread_id "ingreso_*" de las operaciones más recientes.
   * Un flujo que ya no existe (404) se ignora.
   */
  repartosPendientes: async (): Promise<FlujoVista[]> => {
    const operaciones = await operacionesService.listar(undefined, 300);
    const hilos = [...operaciones]
      .filter((o) => o.thread_id.startsWith("ingreso_"))
      .sort((a, b) => b.creado_en.localeCompare(a.creado_en))
      .map((o) => o.thread_id)
      .filter((t, i, todos) => todos.indexOf(t) === i)
      .slice(0, COBROS_A_REVISAR);
    const flujos = await Promise.all(hilos.map((t) => flujosService.ver(t).catch(() => null)));
    return flujos.filter((f): f is FlujoVista => Boolean(f && f.fase === "reparto" && f.reparto));
  },
};
