/** El mandato de la persona (GET/PUT /reglas). Se envía completo: lo que no se edita viaja igual. */

export interface MontoConMoneda {
  monto: string;
  moneda: string;
}

export interface GastoFijo {
  comercio: string;
  monto: string;
  moneda: string;
  prioridad: number;
  [extra: string]: unknown;
}

export interface Reglas {
  moneda_local: string;
  ingresos: {
    porcentaje_impuestos: string;
    ahorro_minimo: string;
    ahorro_maximo: string;
    porcentaje_ahorro: string;
    [extra: string]: unknown;
  };
  pagos: {
    limite_sin_aprobacion: MontoConMoneda;
    presupuesto_mensual: MontoConMoneda;
    comercios_permitidos: string[];
    gastos_fijos: GastoFijo[];
    [extra: string]: unknown;
  };
  seguridad: {
    saldo_minimo: MontoConMoneda[];
    tope_diario_automatico: MontoConMoneda;
    [extra: string]: unknown;
  };
  [extra: string]: unknown;
}
