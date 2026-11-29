import type { FlujoVista, RespuestaReparto } from "../interfaces/flujo/flujo.interface";
import api from "./api";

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
   * Una sola llamada: GET /flujos/esperando?fase=reparto (antes: la lista de operaciones y un
   * GET /flujos/{id} por cada cobro reciente).
   */
  repartosPendientes: async (): Promise<FlujoVista[]> => {
    const { data } = await api.get<FlujoVista[]>("/flujos/esperando", { params: { fase: "reparto", limite: 5 } });
    return data.filter((f) => f.fase === "reparto" && f.reparto);
  },
};
