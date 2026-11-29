import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { isAxiosError } from "axios";
import { NOMBRES_CUENTA, TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { Cotizacion } from "../../interfaces/cuenta/cuenta.interface";
import type { VisualDecision } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import type { DestinoPago } from "../../interfaces/reglas/reglas.interface";
import { explicacionesService } from "../../services/explicaciones.service";
import { operacionesService } from "../../services/operaciones.service";
import { equivalenteEnUsd, formatearMonto, formatearMontoCorto, nombreDestino } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";
import { cotizacionDeBelo, instruccionAlcancia, linkDeBelo, progresoVencimiento, venceEn } from "../../utils/resultado";
import { IconoDeEstado } from "../shared/EstadoBadge";

interface Props {
  op: Operacion;
  alDecidir: () => void;
  /** A dónde va el pago según el gasto fijo del mandato (alias, CBU…), si la persona lo eligió. */
  destinoPago: DestinoPago | null;
  cotizacion: Cotizacion | null;
  /** Con el simulador de belo, el "toque en belo" se hace en /demo (el link de belo no existe). */
  simulado?: boolean;
}

// ─── Textos armados con los datos de la operación ────────────────────────────────────────────

function comercio(op: Operacion): string | null {
  return op.tipo === "pago" && op.destino.startsWith("comercio:") ? nombreDestino(op.destino) : null;
}

function monedaDestino(op: Operacion): string | null {
  return op.moneda_destino ?? cotizacionDeBelo(op)?.monedaDestino ?? null;
}

function monedaEnPalabras(moneda: string | null): string {
  if (moneda === "ARS") return "pesos";
  return moneda ? (NOMBRES_CUENTA[moneda] ?? moneda).toLocaleLowerCase("es") : "tu moneda local";
}

/** "Pagar el coworking central", "Pasar USD 375 a pesos"… */
function queSeHace(op: Operacion): string {
  const nombre = comercio(op);
  if (nombre) return `Pagar ${nombre}`;
  if (op.tipo === "conversion") return `Pasar ${formatearMontoCorto(op.monto, op.moneda)} a ${monedaEnPalabras(monedaDestino(op))}`;
  if (op.tipo === "congelar_tarjeta") return "Congelar tu tarjeta";
  return `${TIPOS[op.tipo]}: ${formatearMontoCorto(op.monto, op.moneda)}`;
}

/** La misma acción como pregunta, para el celular (aprobar-movil.dc.html). */
function pregunta(op: Operacion): string {
  const nombre = comercio(op);
  if (nombre) return `¿Pago ${nombre}?`;
  if (op.tipo === "conversion") return `¿Paso ${formatearMontoCorto(op.monto, op.moneda)} a ${monedaEnPalabras(monedaDestino(op))}?`;
  return `¿${queSeHace(op)}?`;
}

/** "al alias depto.palermo", "al CVU 000…", "a cobros@…". */
function haciaDonde(destino: DestinoPago | null): string | null {
  if (!destino) return null;
  if (destino.tipo === "ALIAS") return `al alias ${destino.direccion}`;
  if (destino.tipo === "CBU" || destino.tipo === "CVU") return `al ${destino.tipo} ${destino.direccion}`;
  return `a ${destino.direccion}`;
}

// ─── Variante 1: requiere_aprobacion (panel de marca, dos columnas) ─────────────────────────

const PorAprobar = ({ op, alDecidir, destinoPago, cotizacion }: Props) => {
  const pedir = useCallback(() => explicacionesService.deOperacion(op.id), [op.id]);
  const { datos } = useConsulta(pedir, undefined, "No se pudo cargar la explicación.");
  const [enviando, setEnviando] = useState<"aprobar" | "rechazar" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const decision = datos?.visuales.find((v): v is VisualDecision => v.tipo === "decision");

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

  const esPago = op.tipo === "pago";
  const botones = (secundario: string) => (
    <>
      <button type='button' className='boton boton--primario' disabled={enviando !== null} onClick={() => void decidir("aprobar")}>
        {enviando === "aprobar" ? "Aprobando…" : esPago ? "Aprobar pago" : "Aprobar"}
      </button>
      <button type='button' className={`boton ${secundario}`} disabled={enviando !== null} onClick={() => void decidir("rechazar")}>
        {enviando === "rechazar" ? "Rechazando…" : "Rechazar"}
      </button>
    </>
  );

  const usd = cotizacion && op.moneda === cotizacion.moneda_local ? equivalenteEnUsd(op.monto, cotizacion.tasa) : null;
  const hacia = haciaDonde(destinoPago);
  // TODO: si el gasto fijo todavía no tiene destino (GastoFijo.destino = null), no hay alias que mostrar.
  // "USD 202,47. Desde tu cuenta en ARS al alias depto.palermo." (aprobaciones.dc.html)
  const detalle = [
    usd && `${usd.replace("≈ ", "")}.`,
    `Desde tu ${nombreDestino(op.origen)}${hacia ? ` ${hacia}` : ""}.`,
  ].filter(Boolean).join(" ");

  return (
    <article className='aprobar' aria-labelledby={`aprobar-${op.id}`}>
      <div className='aprobar__cuerpo'>
        <div className='aprobar__principal'>
          <svg className='aprobar__ilustracion' width='120' height='110' viewBox='0 0 120 110' fill='none' aria-hidden='true'>
            <rect className='neon__anillo' x='34' y='6' width='54' height='96' rx='12' strokeWidth='3' />
            <path className='neon__anillo' d='M52 14h18' strokeWidth='3' strokeLinecap='round' />
            <circle className='aprobar__trazo-blanco' cx='61' cy='56' r='17' strokeWidth='3' />
            <path className='neon__anillo' d='M53 56l6 6 11-12' strokeWidth='3.4' strokeLinecap='round' strokeLinejoin='round' />
            <path className='aprobar__trazo-violeta' d='M14 40c-6 10-6 22 0 32M104 40c6 10 6 22 0 32' strokeWidth='3' strokeLinecap='round' />
          </svg>
          <span className='etiqueta etiqueta--espera'>Necesita tu OK</span>
          <h2 id={`aprobar-${op.id}`} className='aprobar__titulo'>
            <span className='solo-escritorio'>{queSeHace(op)}</span>
            <span className='solo-movil'>{pregunta(op)}</span>
          </h2>
          <p className='aprobar__monto cifra'>{formatearMonto(op.monto, op.moneda)}</p>
          <p className='aprobar__detalle'>{detalle}</p>

          {/* En el celular el porqué va dentro del panel, en una caja */}
          <div className='aprobar__porque-movil solo-movil'>
            <strong className='aprobar__rotulo'>Por qué te pregunto</strong>
            <span>{decision?.por_que ?? op.motivo}</span>
          </div>

          {error && <p className='aviso aviso--error' role='alert'>{error}</p>}
          <div className='acciones aprobar__acciones solo-escritorio'>{botones("boton--contorno")}</div>
        </div>

        <div className='aprobar__razones solo-escritorio'>
          <div className='aprobar__razon'>
            <strong className='aprobar__rotulo'>Por qué te pregunto</strong>
            {/* La regla aplicada en palabras viene de la explicación; mientras carga, el motivo. */}
            <p className='aprobar__texto'>{decision?.por_que ?? "Se sale de tus reglas, así que no lo hago sin tu OK."}</p>
          </div>
          <div className='aprobar__razon'>
            <strong className='aprobar__rotulo'>Qué pensó el agente</strong>
            <p className='aprobar__texto'>“{op.motivo}”</p>
          </div>
        </div>
      </div>
      {/* Celular: los botones salen del panel, a ancho completo; solo uno de los dos grupos se ve */}
      <div className='aprobar__acciones-movil solo-movil'>{botones("boton--contorno")}</div>
    </article>
  );
};

// ─── Variante 2: esperando_persona (mover a la alcancía en la app de belo) ───────────────────

const MoverAAlcancia = ({ op, simulado }: { op: Operacion; simulado: boolean }) => {
  const i = instruccionAlcancia(op);
  const monto = formatearMontoCorto(i?.monto ?? op.monto, i?.moneda ?? op.moneda);
  const alcancia = i?.alcanciaNombre ?? "tu alcancía";
  const saldoAntes = i?.saldoAntes ? formatearMonto(i.saldoAntes, i.moneda ?? op.moneda) : null;
  const link = linkDeBelo(op);

  return (
    <article className='panel tarea' aria-labelledby={`tarea-${op.id}`}>
      <span className='etiqueta etiqueta--espera'>Te toca a ti</span>
      <h2 id={`tarea-${op.id}`} className='tarea__titulo'>Mueve {monto} a tu alcancía {alcancia}</h2>
      <p className='tarea__texto'>belo no deja que un agente deposite en alcancías. Son tres toques:</p>
      <ol className='tarea__pasos'>
        <li>Abre belo y entra a Alcancías</li>
        <li>Elige {alcancia} y toca Depositar</li>
        <li>Escribe {monto} y confirma</li>
      </ol>
      <p className='tarea__nota'>
        <IconoDeEstado icono='reloj' />
        {saldoAntes
          ? `Hoy tiene ${saldoAntes}. Cuando suba ${monto}, lo marco como hecho.`
          : `Cuando vea los ${monto} en tu alcancía, lo marco como hecho.`}
      </p>
      {/* TODO: la API no da un link a la app de belo para las alcancías (resultado.link solo existe al
          confirmar una transferencia). Cuando lo dé, se muestra el botón "Abrir belo". */}
      {simulado
        ? <Link to='/demo' className='boton boton--belo tarea__boton'>Moverlo en el simulador</Link>
        : link && <a className='boton boton--belo tarea__boton' href={link} target='_blank' rel='noopener noreferrer'>Abrir belo</a>}
    </article>
  );
};

// ─── Variante 3: esperando_confirmacion (último toque en belo) ───────────────────────────────

const ConfirmarEnBelo = ({ op, simulado }: { op: Operacion; simulado: boolean }) => {
  const cotizada = cotizacionDeBelo(op);
  const link = linkDeBelo(op);
  const vence = venceEn(op);
  const progreso = progresoVencimiento(op);

  return (
    <article className='panel tarea' aria-labelledby={`tarea-${op.id}`}>
      <span className='etiqueta etiqueta--gris'>Confírmalo en belo</span>
      <h2 id={`tarea-${op.id}`} className='tarea__titulo'>{queSeHace(op)}</h2>
      {cotizada?.montoDestino && cotizada.monedaDestino && (
        <p className='tarea__recibe'>
          Recibes <strong className='cifra'>{formatearMontoCorto(cotizada.montoDestino, cotizada.monedaDestino)}</strong>
          {cotizada.precio && <> a <span className='cifra'>{formatearMontoCorto(cotizada.precio, cotizada.monedaDestino).replace(`${cotizada.monedaDestino} `, "")}</span> por dólar</>}.
        </p>
      )}
      <p className='tarea__texto'>Está dentro de tus reglas. belo igual te pide un último toque para mover el dinero.</p>
      {vence && (
        <div className='vence'>
          <div className='vence__fila'>
            {/* Solo una conversión tiene cotización; en un pago vence la aprobación en belo */}
            <span>{op.tipo === "conversion" ? "La cotización vence en" : "Para confirmarlo te quedan"}</span>
            <strong className='cifra'>{vence.replace("vence en ", "")}</strong>
          </div>
          {progreso && (
            <progress className='vence__barra' value={progreso.restante} max={progreso.total} aria-label='Tiempo que queda para confirmar' />
          )}
        </div>
      )}
      {simulado
        ? <Link to='/demo' className='boton boton--primario tarea__boton'>Confirmar en el simulador</Link>
        : link
          ? <a className='boton boton--primario tarea__boton' href={link} target='_blank' rel='noopener noreferrer'>Confirmar en belo</a>
          : <p className='tarea__nota'>Abre la app de belo: ahí te espera la confirmación.</p>}
    </article>
  );
};

/** Una tarjeta por cosa que espera a la persona; la variante sale del estado (DISENO.md). */
const TarjetaAprobacion = (props: Props) => {
  if (props.op.estado === "esperando_persona") return <MoverAAlcancia op={props.op} simulado={Boolean(props.simulado)} />;
  if (props.op.estado === "esperando_confirmacion") return <ConfirmarEnBelo op={props.op} simulado={Boolean(props.simulado)} />;
  return <PorAprobar {...props} />;
};

export default TarjetaAprobacion;
