import type { VisualCambios } from "../../interfaces/explicacion/explicacion.interface";
import { formatearMonto, nombreDestino } from "../../utils/formato";

/** ¿Cómo cambiaron mis cuentas? Solo lo que Belo ya ejecutó. */
const CambiosPorCuenta = ({ visual }: { visual: VisualCambios }) => (
  <ul className='cambios'>
    {visual.cambios.map((c) => {
      const positivo = Number(c.cambio) > 0;
      return (
        <li key={`${c.cuenta}-${c.moneda}`} className='cambios__fila'>
          <span className='cambios__cuenta'>{nombreDestino(c.cuenta)}</span>
          <span className={`cifra cambios__monto ${positivo ? "cambios__monto--entra" : ""}`}>
            {positivo ? "+" : "−"} {formatearMonto(Math.abs(Number(c.cambio)), c.moneda)}
          </span>
        </li>
      );
    })}
  </ul>
);

export default CambiosPorCuenta;
