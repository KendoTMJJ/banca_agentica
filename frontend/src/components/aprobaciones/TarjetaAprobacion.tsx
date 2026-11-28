import { useCallback, useState } from "react";
import { isAxiosError } from "axios";
import { TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { VisualDecision, VisualLineaTiempo } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import { explicacionesService } from "../../services/explicaciones.service";
import { operacionesService } from "../../services/operaciones.service";
import { formatearMonto, nombreDestino } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";
import LineaTiempo from "../explicacion/LineaTiempo";
import VisualDecisionRegla from "../explicacion/VisualDecisionRegla";

interface Props {
  op: Operacion;
  alDecidir: () => void;
}

/** Qué, cuánto, por qué la retuvo el motor y la razón del agente. Aprobar es la acción que brilla. */
const TarjetaAprobacion = ({ op, alDecidir }: Props) => {
  const pedir = useCallback(() => explicacionesService.deOperacion(op.id), [op.id]);
  const { datos } = useConsulta(pedir, undefined, "No se pudo cargar la explicación.");
  const [enviando, setEnviando] = useState<"aprobar" | "rechazar" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const decision = datos?.visuales.find((v): v is VisualDecision => v.tipo === "decision");
  const linea = datos?.visuales.find((v): v is VisualLineaTiempo => v.tipo === "linea_tiempo");

  const decidir = async (accion: "aprobar" | "rechazar") => {
    setEnviando(accion);
    setError(null);
    try {
      await operacionesService[accion](op.id, { aprobado_por: "valentina" });
      alDecidir();
    } catch (err) {
      if (isAxiosError(err) && err.response?.status === 409) {
        setError(getErrorMessage(err, "Esta operación ya fue decidida."));
        alDecidir();
      } else {
        setError(getErrorMessage(err, "No se pudo enviar tu decisión. Intenta de nuevo."));
      }
    } finally {
      setEnviando(null);
    }
  };

  return (
    <article className='tarjeta aprobacion' aria-label={`${TIPOS[op.tipo]} de ${formatearMonto(op.monto, op.moneda)}`}>
      <header className='aprobacion__cabecera'>
        <div>
          <span className='aprobacion__tipo'>{TIPOS[op.tipo]} · {nombreDestino(op.destino)}</span>
          <p className='aprobacion__monto cifra'>{formatearMonto(op.monto, op.moneda)}</p>
        </div>
        <span className='insignia insignia--espera'><span className='insignia__icono' aria-hidden='true'>⏸</span>Espera tu aprobación</span>
      </header>

      <p className='voz'>{datos?.frases[op.id] ?? op.motivo}</p>
      {decision && <VisualDecisionRegla visual={decision} conPorQue={false} />}

      {error && <p className='aviso aviso--error' role='alert'>{error}</p>}
      <div className='acciones'>
        <button type='button' className='boton boton--primario' disabled={enviando !== null} onClick={() => void decidir("aprobar")}>
          {enviando === "aprobar" ? "Aprobando…" : "Aprobar"}
        </button>
        <button type='button' className='boton boton--contorno boton--peligro' disabled={enviando !== null}
                onClick={() => void decidir("rechazar")}>
          {enviando === "rechazar" ? "Rechazando…" : "Rechazar"}
        </button>
      </div>

      {linea && linea.pasos.length > 0 && (
        <details className='movimiento__detalle'>
          <summary>Ver quién decidió cada paso</summary>
          <LineaTiempo visual={linea} />
        </details>
      )}
    </article>
  );
};

export default TarjetaAprobacion;
