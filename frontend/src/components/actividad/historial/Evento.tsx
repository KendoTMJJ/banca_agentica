import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { isAxiosError } from "axios";
import { ESTADOS, TIPOS } from "../../../constants/estados";
import type { Paso } from "../../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../../interfaces/operacion/operacion.interface";
import type { DestinoPago } from "../../../interfaces/reglas/reglas.interface";
import { operacionesService } from "../../../services/operaciones.service";
import { formatearFecha, formatearHora, formatearMonto, formatearMontoCorto, nombreDestino } from "../../../utils/formato";
import { getErrorMessage } from "../../../utils/getErrorMessage";
import { cotizacionDeBelo, instruccionAlcancia, linkDeBelo, venceEn } from "../../../utils/resultado";
import { IconoDeEstado } from "../../shared/EstadoBadge";
import { DiagnosticoOperacion } from "../MovimientoFila";
import type { Categoria, Evento, GrupoEstado } from "./modelo";

// ─── Íconos ──────────────────────────────────────────────────────────────────────────────────

const TRAZO: Record<Categoria, ReactNode> = {
  cobro: <path d='M12 4v11M7 10l5 5 5-5M5 20h14' />,
  impuestos: <><path d='M19 5L5 19' /><circle cx='7' cy='7' r='2.5' /><circle cx='17' cy='17' r='2.5' /></>,
  ahorro: <><ellipse cx='12' cy='6.5' rx='7' ry='3' /><path d='M5 6.5v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5M5 11.5v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5' /></>,
  conversion: <path d='M7 7h12l-3.5-3.5M17 17H5l3.5 3.5' />,
  pago: <path d='M7 17L17 7M9 7h8v8' />,
  tarjeta: <><rect x='3' y='5' width='18' height='14' rx='2.5' /><path d='M3 10h18M7 15h4' /></>,
};

const ICONO_ESTADO: Record<GrupoEstado, Parameters<typeof IconoDeEstado>[0]["icono"]> = {
  accion: "pausa",
  proceso: "flechas",
  hecho: "check",
  problema: "x",
  cancelado: "menos",
};

/** El ícono del tipo, con una marca chica que cambia con el estado. */
const IconoEvento = ({ categoria, estado }: { categoria: Categoria; estado: GrupoEstado }) => (
  <span className={`evento__icono evento__icono--${categoria}`} aria-hidden='true'>
    <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
         strokeLinecap='round' strokeLinejoin='round'>{TRAZO[categoria]}</svg>
    <span className={`evento__marca evento__marca--${estado}`}><IconoDeEstado icono={ICONO_ESTADO[estado]} /></span>
  </span>
);

const Chevron = () => (
  <svg className='evento__chevron' width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor'
       strokeWidth='2.4' strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    <path d='M6 9l6 6 6-6' />
  </svg>
);

// ─── Textos del evento ───────────────────────────────────────────────────────────────────────

/** El monto como se lee en el feed: lo que entra con "+", lo que se paga con "−". */
function montoDe(e: Evento): { principal: string; secundario: string | null; tono: "entra" | "sale" | "neutro" | "nulo" } | null {
  if (e.cobro?.reparto) {
    return { principal: `+ ${formatearMonto(e.cobro.reparto.total, e.cobro.reparto.moneda)}`, secundario: "Cobro recibido", tono: "entra" };
  }
  const op = e.op;
  if (!op || op.tipo === "congelar_tarjeta") return null;
  // Lo que no se movió (rechazado, frenado, fallido) se ve tachado: no fue dinero que salió
  if (e.estado === "problema" || e.estado === "cancelado") {
    return { principal: formatearMonto(op.monto, op.moneda), secundario: "No se movió", tono: "nulo" };
  }
  if (op.tipo === "pago") {
    return op.estado === "ejecutada"
      ? { principal: `− ${formatearMonto(op.monto, op.moneda)}`, secundario: null, tono: "sale" }
      : { principal: formatearMonto(op.monto, op.moneda), secundario: "Todavía no salió", tono: "neutro" };
  }
  if (op.tipo === "conversion") {
    const c = cotizacionDeBelo(op);
    return {
      principal: formatearMonto(op.monto, op.moneda),
      secundario: c?.montoDestino && c.monedaDestino ? `→ ${formatearMontoCorto(c.montoDestino, c.monedaDestino)}` : null,
      tono: "neutro",
    };
  }
  return { principal: formatearMonto(op.monto, op.moneda), secundario: "Apartado", tono: "neutro" };
}

/** En la fila, textos cortos: el detalle (p. ej. "no se movió dinero") ya está en el monto o al abrir. */
const ESTADO_CORTO: Partial<Record<Operacion["estado"], string>> = {
  fallida: "No se realizó",
  desconocida: "Verificando",
  bloqueada: "Frenado",
};

function textoEstado(e: Evento): string {
  if (e.cobro) return e.cobro.propuesta ? "Espera tu decisión" : "Recibido";
  if (e.op && e.decision?.regla === "pagos.gasto_ya_pagado") return "Ya estaba pagado";
  return e.op ? ESTADO_CORTO[e.op.estado] ?? ESTADOS[e.op.estado]?.texto ?? e.op.estado : "";
}

const QUIEN: Record<Paso["quien"], string> = {
  agente: "El agente",
  motor: "Tus reglas",
  persona: "Tú",
  belo: "belo",
  sistema: "El sistema",
};

// ─── Piezas del despliegue ───────────────────────────────────────────────────────────────────

const Bloque = ({ titulo, children, clase = "" }: { titulo: string; children: ReactNode; clase?: string }) => (
  <section className={`evento__bloque ${clase}`}>
    <h3 className='evento__rotulo'>{titulo}</h3>
    {children}
  </section>
);

const Dato = ({ etiqueta, valor }: { etiqueta: string; valor: ReactNode }) => (
  <div className='evento__dato'>
    <dt>{etiqueta}</dt>
    <dd className='cifra'>{valor}</dd>
  </div>
);

/** "al alias depto.palermo", "a cobros@…", o el nombre de la cuenta. */
function haciaDonde(op: Operacion, destino: DestinoPago | null | undefined, alcancia: string | null): string {
  if (op.tipo === "pago" && destino) return destino.tipo === "ALIAS" ? `Alias ${destino.direccion}` : destino.direccion;
  if ((op.tipo === "separar_impuestos" || op.tipo === "ahorro_rendimiento") && alcancia) return `Alcancía ${alcancia}`;
  if (op.tipo === "conversion") return `Tu cuenta en ${op.moneda_destino ?? "moneda local"}`;
  const nombre = nombreDestino(op.destino);
  return nombre.charAt(0).toLocaleUpperCase("es") + nombre.slice(1);
}

function desdeDonde(op: Operacion): string {
  const nombre = nombreDestino(op.origen);
  return nombre.startsWith("cuenta en") ? `Tu ${nombre}` : nombre.charAt(0).toLocaleUpperCase("es") + nombre.slice(1);
}

interface PropsAccion {
  op: Operacion;
  simulado: boolean;
  alCambiar: () => void;
}

/** Lo que la persona puede hacer ahora mismo con esta operación. Mismas acciones que Aprobaciones. */
const AccionPendiente = ({ op, simulado, alCambiar }: PropsAccion) => {
  const [enviando, setEnviando] = useState<"aprobar" | "rechazar" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const decidir = async (accion: "aprobar" | "rechazar") => {
    setEnviando(accion);
    setError(null);
    try {
      await operacionesService[accion](op.id, { aprobado_por: "valentina" });
      alCambiar();
    } catch (err) {
      setError(isAxiosError(err) && err.response?.status === 409
        ? "Esta operación ya fue decidida."
        : getErrorMessage(err, "No se pudo enviar tu decisión. Intenta de nuevo."));
      alCambiar();
    } finally {
      setEnviando(null);
    }
  };

  if (op.estado === "requiere_aprobacion") {
    return (
      <div className='evento__accion'>
        <p className='evento__accion-texto'>Se sale de tu mandato: no lo hago sin tu OK.</p>
        {error && <p className='aviso aviso--error' role='alert'>{error}</p>}
        <div className='acciones'>
          <button type='button' className='boton boton--primario boton--chico' disabled={enviando !== null} onClick={() => void decidir("aprobar")}>
            {enviando === "aprobar" ? "Aprobando…" : op.tipo === "pago" ? "Aprobar pago" : "Aprobar"}
          </button>
          <button type='button' className='boton boton--contorno boton--chico' disabled={enviando !== null} onClick={() => void decidir("rechazar")}>
            {enviando === "rechazar" ? "Rechazando…" : "Rechazar"}
          </button>
        </div>
      </div>
    );
  }

  if (op.estado === "esperando_persona") {
    const i = instruccionAlcancia(op);
    const monto = formatearMontoCorto(i?.monto ?? op.monto, i?.moneda ?? op.moneda);
    const alcancia = i?.alcanciaNombre ?? "tu alcancía";
    const link = linkDeBelo(op);
    return (
      <div className='evento__accion'>
        <p className='evento__accion-texto'>belo no deja que un agente deposite en alcancías. Muévelo tú en tres toques:</p>
        <ol className='evento__pasos-belo'>
          <li>Abre belo y entra a Alcancías</li>
          <li>Elige {alcancia} y toca Depositar</li>
          <li>Escribe {monto} y confirma</li>
        </ol>
        <div className='acciones'>
          {simulado
            ? <Link to='/demo' className='boton boton--belo boton--chico'>Moverlo en el simulador</Link>
            : link
              ? <a className='boton boton--belo boton--chico' href={link} target='_blank' rel='noopener noreferrer'>Abrir belo</a>
              : <Link to='/aprobaciones' className='boton boton--contorno boton--chico'>Ver en Aprobaciones</Link>}
        </div>
      </div>
    );
  }

  if (op.estado === "esperando_confirmacion") {
    const link = linkDeBelo(op);
    const vence = venceEn(op);
    return (
      <div className='evento__accion'>
        <p className='evento__accion-texto'>
          Está dentro de tus reglas; belo igual te pide un último toque para mover el dinero.{vence ? ` La ${op.tipo === "conversion" ? "cotización" : "aprobación"} ${vence}.` : ""}
        </p>
        <div className='acciones'>
          {simulado
            ? <Link to='/demo' className='boton boton--primario boton--chico'>Confirmar en el simulador</Link>
            : link
              ? <a className='boton boton--primario boton--chico' href={link} target='_blank' rel='noopener noreferrer'>Confirmar en belo</a>
              : <span className='evento__nota'>Abre la app de belo: ahí te espera la confirmación.</span>}
        </div>
      </div>
    );
  }
  return null;
};

// ─── El evento ───────────────────────────────────────────────────────────────────────────────

interface Props {
  evento: Evento;
  abierto: boolean;
  nuevo: boolean;
  alAlternar: () => void;
  alCambiar: () => void;
  simulado: boolean;
  destinos: Record<string, DestinoPago | null | undefined>;
  alcanciaDe: (op: Operacion) => string | null;
}

const EventoMovimiento = ({ evento: e, abierto, nuevo, alAlternar, alCambiar, simulado, destinos, alcanciaDe }: Props) => {
  const op = e.op;
  const monto = montoDe(e);
  const idCuerpo = `evento-${e.id}`;
  const cotizada = op?.tipo === "conversion" ? cotizacionDeBelo(op) : null;
  const comision = op ? (op.resultado?.cotizacion as Record<string, unknown> | undefined)?.comision : undefined;
  const conProblema = op && (op.estado === "fallida" || op.estado === "desconocida");
  const motivoDistinto = op?.motivo && op.motivo !== e.frase ? op.motivo : null;
  const alcancia = op ? alcanciaDe(op) : null;

  return (
    <li id={`fila-${e.id}`} className={`evento evento--${e.estado} ${abierto ? "evento--abierto" : ""} ${nuevo ? "evento--nuevo" : ""}`}>
      <span className={`evento__punto evento__punto--${e.estado}`} aria-hidden='true' />
      <div className='evento__tarjeta'>
        <button type='button' className='evento__cabeza' aria-expanded={abierto} aria-controls={idCuerpo} onClick={alAlternar}>
          <IconoEvento categoria={e.categoria} estado={e.estado} />
          <span className='evento__textos'>
            <span className='evento__meta'>
              {formatearHora(e.fecha)}
              {e.esFactura && <span className='evento__etiqueta'>Factura</span>}
              {e.categoria === "cobro" && <span className='evento__etiqueta evento__etiqueta--cobro'>Cobro</span>}
            </span>
            <span className='evento__titulo'>{e.titulo}</span>
            {e.frase && <span className='evento__frase'>{e.frase}</span>}
          </span>
          <span className='evento__lado'>
            {monto && (
              <span className={`evento__monto evento__monto--${monto.tono} cifra`}>
                <span className='evento__monto-valor'>{monto.principal}</span>
                {monto.secundario && <span className='evento__monto-sub'>{monto.secundario}</span>}
              </span>
            )}
            <span className={`evento__estado evento__estado--${e.estado}`}>
              <IconoDeEstado icono={ICONO_ESTADO[e.estado]} />
              {textoEstado(e)}
            </span>
          </span>
          <Chevron />
          <span className='sr-only'>{abierto ? "Ocultar el detalle" : "Ver el detalle"}</span>
        </button>

        <div id={idCuerpo} className='evento__despliegue' inert={!abierto}>
          <div className='evento__interior'>
            {/* ── Un cobro: cómo se repartió y qué saldos cambiaron ── */}
            {e.cobro && (
              <>
                {e.cobro.reparto && e.cobro.reparto.partes.length > 0 && (
                  <Bloque titulo='Cómo lo repartió el agente' clase='evento__bloque--ancho'>
                    <dl className='evento__datos'>
                      {e.cobro.reparto.partes.map((p) => (
                        <Dato key={p.operacion_id} etiqueta={`${p.etiqueta} · ${ESTADOS[p.estado]?.texto ?? p.estado}`}
                              valor={formatearMonto(p.monto, p.moneda)} />
                      ))}
                      {Number(e.cobro.reparto.resto) > 0 && (
                        <Dato etiqueta='Quedó disponible' valor={formatearMonto(e.cobro.reparto.resto, e.cobro.reparto.moneda)} />
                      )}
                    </dl>
                  </Bloque>
                )}
                {e.cobro.cambios && e.cobro.cambios.cambios.length > 0 && (
                  <Bloque titulo='Qué saldos cambiaron' clase='evento__bloque--ancho'>
                    <dl className='evento__datos'>
                      {e.cobro.cambios.cambios.map((c) => (
                        <Dato key={`${c.cuenta}-${c.moneda}`} etiqueta={nombreDestino(c.cuenta).replace(/^cuenta en /, "Cuenta en ")}
                              valor={Number(c.cambio) < 0
                                ? `− ${formatearMonto(c.cambio.replace("-", ""), c.moneda)}`
                                : `+ ${formatearMonto(c.cambio, c.moneda)}`} />
                      ))}
                    </dl>
                  </Bloque>
                )}
                {e.cobro.propuesta && (
                  <Bloque titulo='Qué sigue' clase='evento__bloque--sigue'>
                    <div className='evento__accion'>
                      <p className='evento__accion-texto'>
                        Te sobraron {formatearMonto(e.cobro.propuesta.sobrante, e.cobro.propuesta.moneda)}. Te propuse poner
                        {" "}{formatearMonto(e.cobro.propuesta.ahorro, e.cobro.propuesta.moneda)} en tus bolsillos
                        {(e.cobro.propuesta.asignaciones ?? []).some((a) => Number(a.monto) > 0)
                          ? ` (${(e.cobro.propuesta.asignaciones ?? []).filter((a) => Number(a.monto) > 0).map((a) => a.nombre).join(", ")})` : ""}.
                      </p>
                      <div className='acciones'>
                        <Link to='/aprobaciones' className='boton boton--primario boton--chico'>Decidir qué guardo</Link>
                      </div>
                    </div>
                  </Bloque>
                )}
              </>
            )}

            {/* ── Una operación ── */}
            {op && (
              <>
                {motivoDistinto && (
                  <Bloque titulo='Qué hizo el agente'>
                    <p className='evento__texto evento__texto--agente'>“{motivoDistinto}”</p>
                  </Bloque>
                )}
                {e.decision?.por_que && (
                  <Bloque titulo='Por qué'>
                    <p className='evento__texto'>{e.decision.por_que}</p>
                    {e.decision.comparacion && (
                      <p className='evento__nota cifra'>
                        Tu límite: {formatearMonto(e.decision.comparacion.limite, e.decision.comparacion.moneda)} · este movimiento:{" "}
                        {e.decision.comparacion.aproximado ? "≈ " : ""}{formatearMonto(e.decision.comparacion.monto, e.decision.comparacion.moneda)}
                        {Number(e.decision.comparacion.veces) >= 1
                          ? ` (${new Intl.NumberFormat("es-AR", { maximumFractionDigits: 1 }).format(Number(e.decision.comparacion.veces))} veces tu límite)`
                          : ""}
                      </p>
                    )}
                  </Bloque>
                )}
                <Bloque titulo='Resultado' clase='evento__bloque--ancho'>
                  <dl className='evento__datos'>
                    <Dato etiqueta={op.estado === "ejecutada" ? "Se movió" : "Monto"} valor={formatearMonto(op.monto, op.moneda)} />
                    {op.tipo !== "congelar_tarjeta" && <Dato etiqueta='Desde' valor={desdeDonde(op)} />}
                    {op.tipo !== "congelar_tarjeta" && <Dato etiqueta='Hacia' valor={haciaDonde(op, destinos[op.destino], alcancia)} />}
                    {cotizada?.montoDestino && cotizada.monedaDestino && (
                      <Dato etiqueta='Recibes' valor={formatearMonto(cotizada.montoDestino, cotizada.monedaDestino)} />
                    )}
                    {cotizada?.precio && cotizada.monedaDestino && (
                      <Dato etiqueta='Cotización de belo' valor={formatearMonto(cotizada.precio, cotizada.monedaDestino)} />
                    )}
                    {typeof comision === "string" && comision !== "" && (
                      <Dato etiqueta='Comisión' valor={formatearMonto(comision, op.moneda)} />
                    )}
                    <Dato etiqueta={op.ejecutado_en ? "Hecho el" : "Creado el"} valor={formatearFecha(op.ejecutado_en ?? op.creado_en)} />
                  </dl>
                </Bloque>

                {(op.estado === "requiere_aprobacion" || op.estado === "esperando_persona" || op.estado === "esperando_confirmacion") && (
                  <Bloque titulo='Qué sigue' clase='evento__bloque--sigue'>
                    <AccionPendiente op={op} simulado={simulado} alCambiar={alCambiar} />
                  </Bloque>
                )}
                {op.estado === "bloqueada" && (
                  <Bloque titulo='Qué sigue'>
                    <p className='evento__texto'>No se movió dinero. Si quieres que pase, cambia tus reglas y BIA lo vuelve a proponer.</p>
                    <Link to='/mandato' className='boton boton--contorno boton--chico evento__boton'>Revisar mi mandato</Link>
                  </Bloque>
                )}
                {op.estado === "rechazada" && (
                  <Bloque titulo='Qué sigue'>
                    <p className='evento__texto'>Lo rechazaste: no se movió dinero.</p>
                  </Bloque>
                )}
                {conProblema && abierto && <DiagnosticoOperacion opId={op.id} />}

                {e.pasos.length > 0 && (
                  <Bloque titulo='Paso a paso' clase='evento__bloque--ancho'>
                    <ol className='evento__linea'>
                      {e.pasos.map((p, i) => (
                        <li key={`${p.fecha}-${i}`} className='evento__paso'>
                          <span className='evento__paso-quien'>{QUIEN[p.quien] ?? p.quien}</span>
                          <span className='evento__paso-texto'>{p.texto.replaceAll("_", " ")}</span>
                          <time className='evento__paso-hora cifra' dateTime={p.fecha}>{formatearHora(p.fecha)}</time>
                        </li>
                      ))}
                    </ol>
                  </Bloque>
                )}
                <p className='evento__soporte'>
                  {TIPOS[op.tipo]} · referencia <span className='evento__ref' title={op.id}>{op.id.slice(0, 8)}</span>
                  {e.contexto ? ` · del cobro: ${e.contexto}` : ""}
                </p>
              </>
            )}
          </div>
        </div>
      </div>
    </li>
  );
};

export default EventoMovimiento;
