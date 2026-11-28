import type { DecisionPersona, EstadoOperacion, Operacion } from "../interfaces/operacion/operacion.interface";
import api from "./api";

export const operacionesService = {
  listar: async (estado?: EstadoOperacion, limite = 100): Promise<Operacion[]> => {
    const { data } = await api.get<Operacion[]>("/operaciones", { params: { estado, limite } });
    return data;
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
