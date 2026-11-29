import { useCallback } from "react";
import { useConsulta } from "../../hooks/useConsulta";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import type { VisualDecision } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import type { DestinoPago } from "../../interfaces/reglas/reglas.interface";
import { explicacionesService } from "../../services/explicaciones.service";
import { flujosService } from "../../services/flujos.service";
import { formatearHora, formatearMonto, formatearPorcentaje } from "../../utils/formato";
import { IconoDeEstado } from "../shared/EstadoBadge";
import MovimientoFila from "./MovimientoFila";

interface Props {
  ingresoId: string;
  operaciones: Operacion[];
  alcancias: Alcancia[];
  /** Destino del gasto fijo por comercio ("comercio:<nombre>" → alias, CBU…). */
  destinos: Record<string, DestinoPago | null | undefined>;
}

/** "Hoy", "Ayer" o "3 de noviembre", según la primera operación del cobro. */
function diaDelCobro(operaciones: Operacion[]): string {
  const primera = operaciones.reduce((min, o) => (!min || o.creado_en < min ? o.creado_en : min), "");
  const d = new Date(primera);
  if (Number.isNaN(d.getTime())) return "";
  const dias = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(primera).setHours(0, 0, 0, 0)) / 86400000);
  if (dias <= 0) return "Hoy";
  if (dias === 1) return "Ayer";
  return new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "long" }).format(d);
}

/** Todo lo que pasó con un cobro: cada decisión con su porqué, su estado y lo que sobró. */
const IngresoExplicado = ({ ingresoId, operaciones, destinos }: Props) => {
  const pedir = useCallback(() => explicacionesService.deIngreso(ingresoId), [ingresoId]);
  const { datos, error } = useConsulta(pedir, 10000, "No se pudo cargar la explicación de este cobro.");
  const pedirFlujo = useCallback(() => flujosService.ver(`ingreso_${ingresoId}`).catch(() => null), [ingresoId]);
  const flujo = useConsulta(pedirFlujo, 10000);
  const propuesta = flujo.datos?.fase === "reparto" ? flujo.datos.reparto : null;

  const decisiones = new Map((datos?.visuales ?? [])
    .filter((v): v is VisualDecision => v.tipo === "decision")
    .map((v) => [v.operacion_id, v]));
  const ordenadas = [...operaciones].sort((a, b) => a.creado_en.localeCompare(b.creado_en));
  const dia = diaDelCobro(operaciones);
  // TODO: cuando exista GET /ingresos/{id} (cliente, monto, moneda, fecha), armar el título con esos campos.
  const titulo = datos?.titulo ? `${dia}, ${datos.titulo.charAt(0).toLocaleLowerCase("es")}${datos.titulo.slice(1)}` : `${dia}, un cobro`;

  return (
    <section className='panel cobro-feed' aria-label={titulo}>
      <h2 className='cobro-feed__titulo'>{titulo}</h2>
      {error && !datos && <p className='aviso aviso--error'>{error}</p>}
      {ordenadas.map((op) => (
        <MovimientoFila key={op.id} op={op} frase={datos?.frases[op.id]} decision={decisiones.get(op.id)}
                        destinoPago={op.tipo === "pago" ? destinos[op.destino] : null} />
      ))}
      {propuesta && (
        <article className='movimiento'>
          <div className='movimiento__cuerpo'>
            <p className='movimiento__frase'>Te propuse repartir el {formatearPorcentaje(propuesta.porcentaje_ahorro)} de lo que sobró entre tus bolsillos.</p>
            <span className='movimiento__meta cifra'>
              {(propuesta.asignaciones ?? []).filter((a) => Number(a.monto) > 0)
                .map((a) => `${formatearMonto(a.monto, propuesta.moneda)} a «${a.nombre}»`).join(", ") || "Nada a tus bolsillos"}{" "}
              y {formatearMonto(propuesta.liquido, propuesta.moneda)} en tu cuenta. Propuesta {propuesta.ronda} de {propuesta.max_rondas}.
              {ordenadas.length > 0 && ` ${formatearHora(ordenadas[ordenadas.length - 1].creado_en)}`}
            </span>
          </div>
          <span className='estado estado--espera movimiento__estado'><IconoDeEstado icono='pausa' />Espera tu decisión</span>
        </article>
      )}
    </section>
  );
};

export default IngresoExplicado;
