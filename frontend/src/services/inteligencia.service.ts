import { isAxiosError } from "axios";
import type { Diagnostico, Respuesta, Simulacion } from "../interfaces/inteligencia/inteligencia.interface";
import type { Reglas } from "../interfaces/reglas/reglas.interface";
import api from "./api";

/** Lo que el agente calcula y explica a pedido: simulación del mandato (y preguntas, diagnóstico). */
export const inteligenciaService = {
  /** Cómo te iría con un mandato (el borrador, sin guardarlo) en cuatro meses posibles. */
  simularMandato: async (borrador: Reglas): Promise<Simulacion> => {
    const { data } = await api.post<Simulacion>("/mandato/simular", borrador);
    return data;
  },
  /** La persona pregunta por sus decisiones; responde la IA solo con sus datos. */
  preguntar: async (pregunta: string): Promise<Respuesta> => {
    const { data } = await api.post<Respuesta>("/preguntas", { pregunta });
    return data;
  },
  preguntasAnteriores: async (limite = 10): Promise<Respuesta[]> => {
    const { data } = await api.get<Respuesta[]>("/preguntas", { params: { limite } });
    return data;
  },
  /** 404 si la operación salió bien o sigue en curso: se devuelve null. */
  diagnostico: async (opId: string): Promise<Diagnostico | null> => {
    try {
      const { data } = await api.get<Diagnostico>(`/diagnostico/${opId}`);
      return data;
    } catch (err) {
      if (isAxiosError(err) && err.response?.status === 404) return null;
      throw err;
    }
  },
};
