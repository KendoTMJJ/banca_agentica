import type { Explicacion } from "../interfaces/explicacion/explicacion.interface";
import api from "./api";

/** ia=false responde al instante con frases de plantilla; ia=true las redacta con IA (más lento). */
export const explicacionesService = {
  deIngreso: async (ingresoId: string, ia = false): Promise<Explicacion> => {
    const { data } = await api.get<Explicacion>(`/explicaciones/ingreso/${ingresoId}`, { params: { ia } });
    return data;
  },
  deOperacion: async (operacionId: string, ia = false): Promise<Explicacion> => {
    const { data } = await api.get<Explicacion>(`/explicaciones/operacion/${operacionId}`, { params: { ia } });
    return data;
  },
};
