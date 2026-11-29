import type { DecisionPersona, EstadoOperacion, Operacion } from "../interfaces/operacion/operacion.interface";
import api from "./api";

const LIMITE_COMPARTIDO = 300;

export const operacionesService = {
  /** Siempre se piden las mismas 300 (y se recorta aquí): así todas las pantallas comparten la consulta. */
  listar: async (estado?: EstadoOperacion, limite = 100): Promise<Operacion[]> => {
    const { data } = await api.get<Operacion[]>("/operaciones", { params: { estado, limite: LIMITE_COMPARTIDO } });
    return data.slice(0, limite);
  },
  aprobar: async (id: string, decision: DecisionPersona = {}): Promise<Operacion> => {
    const { data } = await api.post<Operacion>(`/operaciones/${id}/aprobar`, decision);
    return data;
  },
  rechazar: async (id: string, decision: DecisionPersona = {}): Promise<Operacion> => {
    const { data } = await api.post<Operacion>(`/operaciones/${id}/rechazar`, decision);
    return data;
  },
  reconciliar: async (id: string): Promise<Operacion> => {
    const { data } = await api.post<Operacion>(`/operaciones/${id}/reconciliar`);
    return data;
  },
};
