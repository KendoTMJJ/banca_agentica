export interface IngresoDemo {
  cliente: string;
  monto: string;
  moneda?: string;
}

export interface RespuestaIngreso {
  ingreso_id: string;
  thread_id: string | null;
  flujo_provisional: boolean;
  aviso: string | null;
}

export interface ResultadoRevision {
  nuevos: RespuestaIngreso[];
  revisados: number;
  ignorados: number;
}

export type ModoFalla = "caida_antes" | "timeout_despues" | null;
