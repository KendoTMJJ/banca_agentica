import type { Reglas } from "../interfaces/reglas/reglas.interface";
import api from "./api";

export const reglasService = {
  obtener: async (): Promise<Reglas> => {
    const { data } = await api.get<Reglas>("/reglas");
    return data;
  },
  guardar: async (reglas: Reglas): Promise<Reglas> => {
    const { data } = await api.put<Reglas>("/reglas", reglas);
    return data;
  },
};
