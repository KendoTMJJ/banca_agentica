import type { Alcancia, Cotizacion, EventoBitacora, Saldo, Salud } from "../interfaces/cuenta/cuenta.interface";
import api from "./api";

export const cuentaService = {
  saldos: async (): Promise<Saldo[]> => {
    const { data } = await api.get<Saldo[]>("/saldos");
    return data;
  },
  cotizacion: async (): Promise<Cotizacion> => {
    const { data } = await api.get<Cotizacion>("/cotizacion");
    return data;
  },
  bitacora: async (limite = 50, operacionId?: string): Promise<EventoBitacora[]> => {
    const { data } = await api.get<EventoBitacora[]>("/bitacora", { params: { limite, operacion_id: operacionId } });
    return data;
  },
  alcancias: async (): Promise<Alcancia[]> => {
    const { data } = await api.get<Alcancia[]>("/alcancias");
    return data;
  },
  salud: async (): Promise<Salud> => {
    const { data } = await api.get<Salud>("/salud");
    return data;
  },
};
