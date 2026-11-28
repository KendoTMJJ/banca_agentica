import type { AnalisisFactura, FacturaEntrada } from "../interfaces/factura/factura.interface";
import api from "./api";

/** Facturas de gastos fijos: el agente la lee, la contrasta y prepara el pago con el mandato. */
export const facturasService = {
  /** 422 si la factura no corresponde a un gasto fijo del mandato. */
  subir: async (factura: FacturaEntrada): Promise<AnalisisFactura> => {
    const { data } = await api.post<AnalisisFactura>("/facturas", factura);
    return data;
  },
  listar: async (limite = 30): Promise<AnalisisFactura[]> => {
    const { data } = await api.get<AnalisisFactura[]>("/facturas", { params: { limite } });
    return data;
  },
};
