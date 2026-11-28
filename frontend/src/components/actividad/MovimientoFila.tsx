import { useCallback } from "react";
import { useConsulta } from "../../hooks/useConsulta";
import type { VisualDecision } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import type { DestinoPago } from "../../interfaces/reglas/reglas.interface";
import { inteligenciaService } from "../../services/inteligencia.service";
import { formatearHora, formatearMonto, formatearMontoCorto, nombreDestino } from "../../utils/formato";
import { cotizacionDeBelo, instruccionAlcancia } from "../../utils/resultado";
import EstadoBadge, { IconoDeEstado } from "../shared/EstadoBadge";

interface Props {
  op: Operacion;
  frase?: string;
  decision?: VisualDecision;
  destinoPago?: DestinoPago | null;
}

/** Regla del motor cuando el gasto fijo ya se pagó (por fuera o en curso): explicador.py. */
const YA_PAGADO = "pagos.gasto_ya_pagado";

/** Los metadatos de la fila: cuánto, a dónde, la regla y la hora. Solo datos de la operación. */
function metadatos(op: Operacion, decision?: VisualDecision, destinoPago?: DestinoPago | null): string {
  const partes: string[] = [formatearMonto(op.monto, op.moneda)];
  const cotizada = op.tipo === "conversion" ? cotizacionDeBelo(op) : null;
  const instruccion = op.estado === "esperando_persona" ? instruccionAlcancia(op) : null;

  if (cotizada?.montoDestino && cotizada.monedaDestino) {
    const tasa = cotizada.precio ? ` a ${formatearMontoCorto(cotizada.precio, cotizada.monedaDestino).replace(`${cotizada.monedaDestino} `, "")}, cotización de belo en ese momento` : "";
    partes[0] = `Recibes ${formatearMontoCorto(cotizada.montoDestino, cotizada.monedaDestino)}${tasa}.`;
  } else if (instruccion) {
    partes.push(`para tu alcancía ${instruccion.alcanciaNombre ?? ""}. Falta que los muevas tú.`.replace("  ", " "));
  } else if (op.tipo === "pago" && destinoPago) {
    partes.push(`${destinoPago.tipo === "ALIAS" ? "al alias " : "a "}${destinoPago.direccion}.`);
  } else if (op.tipo === "pago" || op.destino.startsWith("alcancia")) {
    partes.push(`a ${nombreDestino(op.destino)}.`);
  } else {
    partes[0] = `${partes[0]}.`;
  }
  if (decision?.por_que && decision.regla !== YA_PAGADO && op.estado !== "ejecutada") partes.push(`Regla: ${decision.por_que}`);
  if (op.estado === "fallida") partes.push("No se movió dinero.");
  return `${partes.join(" ")} ${formatearHora(op.creado_en)}`.trim();
}

const SE_MOVIO = { no: "No se movió dinero.", si: "Sí se movió dinero.", verificando: "Estoy verificando si se movió dinero." } as const;

/** GET /diagnostico/{op_id}: qué pasó con una operación que no se completó y qué sigue. */
export const DiagnosticoOperacion = ({ opId }: { opId: string }) => {
  const pedir = useCallback(() => inteligenciaService.diagnostico(opId), [opId]);
  const { datos } = useConsulta(pedir, 30000);
  if (!datos) return null;
  return (
    <div className='diagnostico'>
      <strong className='diagnostico__titulo'>Qué pasó</strong>
      <span className='diagnostico__texto'>
        {datos.que_paso}
        {!datos.que_paso.includes("dinero") && ` ${SE_MOVIO[datos.se_movio_dinero]}`}
      </span>
      {datos.opciones.length > 0 && <span className='diagnostico__opciones'>Qué sigue: {datos.opciones.join(" ")}</span>}
      {datos.codigo && <span className='diagnostico__codigo'>Código para soporte: {datos.codigo}</span>}
    </div>
  );
};

/** Una decisión del agente: la frase en grande, los metadatos debajo y el estado a la derecha. */
const MovimientoFila = ({ op, frase, decision, destinoPago }: Props) => {
  const yaPagado = decision?.regla === YA_PAGADO;
  const conProblema = op.estado === "fallida" || op.estado === "desconocida";
  return (
    <article className='movimiento'>
      <div className='movimiento__cuerpo'>
        <p className='movimiento__frase'>{frase ?? op.explicacion ?? op.motivo}</p>
        <span className='movimiento__meta cifra'>{metadatos(op, decision, destinoPago)}</span>
        {conProblema && <DiagnosticoOperacion opId={op.id} />}
      </div>
      {yaPagado ? (
        <span className='estado estado--hecho movimiento__estado'><IconoDeEstado icono='check' />Ya estaba pagado</span>
      ) : (
        <span className='movimiento__estado'><EstadoBadge estado={op.estado} /></span>
      )}
    </article>
  );
};

export default MovimientoFila;
