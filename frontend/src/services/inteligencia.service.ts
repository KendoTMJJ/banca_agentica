import type { Simulacion } from "../interfaces/inteligencia/inteligencia.interface";
import type { Reglas } from "../interfaces/reglas/reglas.interface";
import api from "./api";

/** Lo que el agente calcula y explica a pedido: simulación del mandato (y preguntas, diagnóstico). */
export const inteligenciaService = {
  /** Cómo te iría con un mandato (el borrador, sin guardarlo) en cuatro meses posibles. */
  simularMandato: async (borrador: Reglas): Promise<Simulacion> => {
    const { data } = await api.post<Simulacion>("/mandato/simular", borrador);
    return data;
  },
};
