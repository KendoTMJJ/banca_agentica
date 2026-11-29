import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import VisualRepartoBar from "../../components/explicacion/VisualRepartoBar";
import CarruselCotizaciones from "../../components/resumen/CarruselCotizaciones";
import Bandera from "../../components/shared/Bandera";
import { describirCuenta, ESPERAN_A_LA_PERSONA, ESTADOS, TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { Alcancia, Cotizacion } from "../../interfaces/cuenta/cuenta.interface";
import type { Explicacion, VisualReparto } from "../../interfaces/explicacion/explicacion.interface";
import type { PropuestaReparto } from "../../interfaces/flujo/flujo.interface";
import type { EstadoOperacion, Operacion, TipoOperacion } from "../../interfaces/operacion/operacion.interface";
import { cuentaService } from "../../services/cuenta.service";
import { demoService } from "../../services/demo.service";
import { explicacionesService } from "../../services/explicaciones.service";
import { flujosService } from "../../services/flujos.service";
import { operacionesService } from "../../services/operaciones.service";
import { reglasService } from "../../services/reglas.service";
import { agruparPorIngreso, type GrupoIngreso } from "../../utils/agrupar";
import { equivalenteEnUsd, formatearHora, formatearMonto, formatearMontoCorto, formatearPorcentaje, nombreDestino } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";
import { onboardingCompleto } from "../../utils/onboarding";
import { cotizacionDeBelo, instruccionAlcancia, venceEn } from "../../utils/resultado";

const Sonrisa = () => (
  <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
    <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
  </svg>
);

/** "HOY 10:12" o "12 NOV. 10:12": cuándo empezó a repartirse el cobro. */
function cuandoLlego(operaciones: Operacion[]): string {
  const primera = operaciones.reduce((min, o) => (!min || o.creado_en < min ? o.creado_en : min), "");
  const d = new Date(primera);
  if (Number.isNaN(d.getTime())) return "";
  const hoy = new Date().toDateString() === d.toDateString();
  const dia = hoy ? "hoy" : new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "short" }).format(d);
  return `${dia} ${formatearHora(primera)}`;
}

/** La decisión que mejor muestra el criterio del agente: la conversión, si no el ahorro. */
const PREFERIDAS: TipoOperacion[] = ["conversion", "ahorro_rendimiento", "pago", "separar_impuestos"];

/**
 * Título de cada dato de la franja. Una conversión que belo ya cotizó dice cuánto se recibe
 * ("USD 375 son ARS 648.251"); el resto, a dónde fue ("USD 75 a impuestos"). Si la etiqueta ya
 * trae la preposición ("A pesos"), no se repite.
 */
function tituloParte(monto: string, moneda: string, etiqueta: string, op: Operacion | undefined): string {
  const cotizada = op?.tipo === "conversion" ? cotizacionDeBelo(op) : null;
  if (cotizada?.montoDestino && cotizada.monedaDestino) {
    return `${formatearMontoCorto(monto, moneda)} son ${formatearMontoCorto(cotizada.montoDestino, cotizada.monedaDestino)}`;
  }
  // TODO: una conversión todavía sin cotizar en belo no tiene monto recibido; se muestra a dónde va.
  const destino = etiqueta.toLocaleLowerCase("es");
  return `${formatearMontoCorto(monto, moneda)} ${destino.startsWith("a ") ? destino : `a ${destino}`}`;
}

/** "Confírmalo en belo, vence en 14 min": el estado de la parte con su vencimiento, si lo tiene. */
function estadoParte(estado: EstadoOperacion, op: Operacion | undefined): string {
  const texto = ESTADOS[estado]?.texto ?? estado;
  const vence = op && estado === "esperando_confirmacion" ? venceEn(op) : null;
  return vence ? `${texto}, ${vence}` : texto;
}

/** Los pagos que el reparto no muestra como partes: van a cajas propias (no bloqueados ni rechazados). */
function pagosDelCobro(grupo: GrupoIngreso): Operacion[] {
  return grupo.operaciones.filter((o) => o.tipo === "pago" && !["bloqueada", "rechazada", "fallida"].includes(o.estado));
}

/** "Adobe y Streaming Plus". */
function nombresDePagos(pagos: Operacion[]): string {
  const nombres = pagos.map((o) => {
    const n = nombreDestino(o.destino);
    return n.charAt(0).toLocaleUpperCase("es") + n.slice(1);
  });
  return nombres.length > 1 ? `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}` : nombres[0] ?? "";
}

/** "5.00%" → "5%". */
function tasaAnual(valor: string | null | undefined): string | null {
  if (!valor) return null;
  const numero = Number(valor.replace("%", "").trim());
  return Number.isFinite(numero) ? formatearPorcentaje(numero) : valor;
}

// ─── Panel de marca: el último cobro con su reparto ──────────────────────────────────────────

interface PropsCobro {
  grupo: GrupoIngreso;
  esperan: number;
  datos: Explicacion | null;
  error: string | null;
  propuesta: PropuestaReparto | null;
  porcentajeImpuestos: string | null;
}

const PanelCobro = ({ grupo, esperan, datos, error, propuesta, porcentajeImpuestos }: PropsCobro) => {
  const reparto = datos?.visuales.find((v): v is VisualReparto => v.tipo === "reparto");
  const pagos = pagosDelCobro(grupo);
  const pagosHechos = pagos.every((o) => o.estado === "ejecutada");
  const estadoPagos = pagos.find((o) => o.estado !== "ejecutada");
  return (
      <section className='panel-marca' aria-labelledby='titulo-cobro'>
        <div className='panel-marca__cuerpo'>
          <div className='cobro__texto'>
            <Sonrisa />
            <span className='etiqueta'>Cobro recibido {cuandoLlego(grupo.operaciones)}</span>
            {/* TODO: cuando exista GET /ingresos/{id} (cliente, monto, moneda, fecha), armar el texto
                con esos campos. Hoy el título y la bajada vienen armados en la explicación. */}
            <h1 id='titulo-cobro' className='cobro__titulo'>
              {datos?.titulo ?? (error ? "Llegó un cobro" : "Armando la explicación…")}
            </h1>
            {datos && <p className='cobro__bajada'>{datos.resumen}</p>}
            {error && !datos && <p className='cobro__bajada'>{error}</p>}
            <div className='acciones acciones--apiladas cobro__acciones'>
              {propuesta ? (
                <>
                  <Link to='/aprobaciones' className='boton boton--primario'>Decidir qué hago con lo que sobró</Link>
                  <Link to='/actividad' className='boton boton--negro'>Ver cada movimiento</Link>
                </>
              ) : (
                <>
                  <Link to='/actividad' className='boton boton--primario'>Ver cada movimiento</Link>
                  {esperan > 0 && <Link to='/aprobaciones' className='boton boton--negro'>Revisar lo pendiente</Link>}
                </>
              )}
            </div>
          </div>
          {reparto && (
            <VisualRepartoBar visual={reparto} pagos={pagos} porcentajeImpuestos={porcentajeImpuestos}
                              sobrante={propuesta ? { monto: propuesta.sobrante, moneda: propuesta.moneda } : null} />
          )}
        </div>

        {reparto && (reparto.partes.length > 0 || pagos.length > 0 || propuesta) && (
          <ul className='franja' aria-label='Cómo quedó cada parte'>
            {reparto.partes.map((p) => {
              const info = ESTADOS[p.estado as EstadoOperacion];
              const op = grupo.operaciones.find((o) => o.id === p.operacion_id);
              return (
                <li key={p.operacion_id} className='franja__dato'>
                  <strong className='franja__titulo'>{tituloParte(p.monto, p.moneda, p.etiqueta, op)}</strong>
                  <em className={`franja__estado tono--${info?.tono ?? "neutro"}`}>{estadoParte(p.estado as EstadoOperacion, op)}</em>
                </li>
              );
            })}
            {pagos.length > 0 && (
              <li className='franja__dato'>
                <strong className='franja__titulo'>{nombresDePagos(pagos)}</strong>
                {/* Sin el total de los pagos: el front no suma montos. */}
                <em className={`franja__estado tono--${pagosHechos ? "hecho" : ESTADOS[estadoPagos?.estado ?? "propuesta"].tono}`}>
                  {pagosHechos ? (pagos.length === 1 ? "Pagado" : "Pagados") : estadoParte(estadoPagos!.estado, estadoPagos)}
                </em>
              </li>
            )}
            {propuesta && (
              <li className='franja__dato'>
                <strong className='franja__titulo'>{formatearMontoCorto(propuesta.sobrante, propuesta.moneda)} sobraron</strong>
                <em className='franja__estado tono--espera'>Espera tu decisión</em>
              </li>
            )}
          </ul>
        )}
      </section>
  );
};

const PanelSinCobros = () => (
  <section className='panel-marca' aria-labelledby='titulo-cobro'>
    <div className='panel-marca__cuerpo'>
      <div className='cobro__texto'>
        <Sonrisa />
        <span className='etiqueta'>Todavía sin cobros</span>
        <h1 id='titulo-cobro' className='cobro__titulo'>Tu dinero, dentro de tus reglas</h1>
        <p className='cobro__bajada'>Cuando un cliente te pague, el agente lo reparte según tus reglas y acá verás a dónde fue cada peso y por qué.</p>
        <div className='acciones acciones--apiladas cobro__acciones'>
          <Link to='/mandato' className='boton boton--primario'>Revisar tus reglas</Link>
          <Link to='/demo' className='boton boton--negro'>Simular un cobro</Link>
        </div>
      </div>
    </div>
  </section>
);

// ─── Lo que espera a la persona ──────────────────────────────────────────────────────────────

const ETIQUETA_ESPERA: Partial<Record<EstadoOperacion, { texto: string; clase: string }>> = {
  requiere_aprobacion: { texto: "Espera tu OK", clase: "etiqueta--espera" },
  esperando_persona: { texto: "Te toca a ti", clase: "etiqueta--espera" },
  esperando_confirmacion: { texto: "Confírmalo en belo", clase: "etiqueta--gris" },
};

/** "Coworking central" para un pago a un comercio; si no es un pago, el tipo ("Conversión"). */
function quienNecesitaTuOk(op: Operacion): string {
  if (op.tipo !== "pago" || !op.destino.startsWith("comercio:")) return TIPOS[op.tipo] ?? op.tipo;
  const comercio = nombreDestino(op.destino);
  return comercio.charAt(0).toLocaleUpperCase("es") + comercio.slice(1);
}

/** "Viaje 600 USD, Inversión 200 USD" — lo que la propuesta pone en cada bolsillo. */
function enBolsillos(propuesta: PropuestaReparto): string {
  const con = (propuesta.asignaciones ?? []).filter((a) => Number(a.monto) > 0);
  return con.map((a) => `${a.nombre} ${formatearMontoCorto(a.monto, propuesta.moneda)}`).join(", ");
}

const PanelPropuesta = ({ propuesta, cuantas }: { propuesta: PropuestaReparto; cuantas: number; alcancias: Alcancia[] }) => {
  const reparto = enBolsillos(propuesta);
  const rinde = tasaAnual(propuesta.rendimiento_liquido);
  return (
    <section className='panel pendiente-resumen' aria-live='polite' aria-labelledby='titulo-pendiente'>
      <div className='pendiente-resumen__texto'>
        <span className='etiqueta etiqueta--espera'>{cuantas === 1 ? "1 cosa espera por ti" : `${cuantas} cosas esperan por ti`}</span>
        <h2 id='titulo-pendiente' className='titulo-panel'>
          Te sobraron {formatearMonto(propuesta.sobrante, propuesta.moneda)}. ¿Pongo {formatearMonto(propuesta.ahorro, propuesta.moneda)} en tus bolsillos?
        </h2>
        <p className='pendiente-resumen__detalle'>
          {reparto ? `El agente propone: ${reparto}` : "El agente propone dejar todo en tu cuenta"}
          {` y ${formatearMontoCorto(propuesta.liquido, propuesta.moneda)} en tu cuenta`}
          {rinde ? `, que rinde ${rinde} anual` : ""}. {propuesta.razon}
        </p>
      </div>
      <div className='acciones'>
        <Link to='/aprobaciones' className='boton boton--primario'>Revisar la propuesta</Link>
        {cuantas > 1 && <Link to='/aprobaciones' className='boton boton--contorno'>Ver las {cuantas}</Link>}
      </div>
    </section>
  );
};

/**
 * Lo que la persona tiene que hacer, según lo que espera la operación: su OK, un último toque en
 * belo o mover la plata a la alcancía (no todo lo pendiente es "necesita tu OK").
 */
function tituloPendiente(op: Operacion): string {
  if (op.estado === "esperando_persona") {
    const i = instruccionAlcancia(op);
    return `Mueve ${formatearMontoCorto(i?.monto ?? op.monto, i?.moneda ?? op.moneda)} a tu alcancía ${i?.alcanciaNombre ?? ""}`.trim();
  }
  if (op.estado === "esperando_confirmacion") {
    return `Confirma en belo: ${(TIPOS[op.tipo] ?? op.tipo).toLocaleLowerCase("es")} de ${formatearMontoCorto(op.monto, op.moneda)}`;
  }
  return `${quienNecesitaTuOk(op)} necesita tu OK`;
}

const PanelPendiente = ({ op, cuantas, cotizacion }: { op: Operacion; cuantas: number; cotizacion: Cotizacion | null }) => {
  const etiqueta = ETIQUETA_ESPERA[op.estado] ?? { texto: "Espera tu OK", clase: "etiqueta--espera" };
  const usd = cotizacion && op.moneda === cotizacion.moneda_local ? equivalenteEnUsd(op.monto, cotizacion.tasa) : null;
  return (
    <section className='panel pendiente-resumen' aria-live='polite' aria-labelledby='titulo-pendiente'>
      <div className='pendiente-resumen__texto'>
        <span className={`etiqueta ${etiqueta.clase}`}>{etiqueta.texto}</span>
        <h2 id='titulo-pendiente' className='titulo-panel'>{tituloPendiente(op)}</h2>
        <p className='pendiente-resumen__monto cifra'>
          {formatearMonto(op.monto, op.moneda)}{usd && ` (${usd})`}
        </p>
        <p className='pendiente-resumen__detalle'>{op.motivo}</p>
      </div>
      <div className='acciones'>
        <Link to='/aprobaciones' className='boton boton--primario'>
          {op.estado === "requiere_aprobacion" ? "Revisar y aprobar" : "Ver qué hacer"}
        </Link>
        {cuantas > 1 && <Link to='/aprobaciones' className='boton boton--contorno'>Ver los {cuantas} pendientes</Link>}
      </div>
    </section>
  );
};

// ─── Por qué lo hizo y saldos ────────────────────────────────────────────────────────────────

/** "A ARS 1.728,67, la cotización de belo en ese momento." si belo cotizó; si no, tipo, monto y hora. */
function metaDecision(op: Operacion): string {
  const cotizada = op.tipo === "conversion" ? cotizacionDeBelo(op) : null;
  if (cotizada?.precio && cotizada.monedaDestino) {
    return `A ${formatearMonto(cotizada.precio, cotizada.monedaDestino)}, la cotización de belo en ese momento.`;
  }
  // TODO: belo real puede no devolver `precio` al cotizar, y una conversión sin cotizar no tiene
  // tasa guardada en la operación. Cuando la API la exponga, mostrar "A ARS x, la cotización…".
  return `${TIPOS[op.tipo]} · ${formatearMonto(op.monto, op.moneda)} · ${formatearHora(op.creado_en)}`;
}

const PanelPorQue = ({ op, frase }: { op: Operacion; frase?: string }) => (
  <section className='panel porque' aria-labelledby='titulo-porque'>
    <span id='titulo-porque' className='etiqueta'>Por qué lo hizo</span>
    <p className='porque__cita'>“{frase ?? op.motivo}”</p>
    <p className='porque__meta cifra'>{metaDecision(op)}</p>
    <Link to='/actividad' className='boton boton--contorno porque__preguntar'>Pregúntale algo a tu agente</Link>
  </section>
);

const PanelSaldos = ({ alcancias, monedaLocal }: { alcancias: Alcancia[]; monedaLocal: string | null }) => {
  const saldos = useConsulta(cuentaService.saldos, 10000, "No se pudieron leer tus saldos en belo.");
  // belo devuelve una cuenta por moneda aunque esté vacía: se muestran dólares, la moneda local
  // y cualquier otra que tenga saldo.
  const visibles = (saldos.datos ?? []).filter((s) => s.moneda === "USD" || s.moneda === monedaLocal || Number(s.disponible) > 0);
  return (
    <section className='panel saldos' aria-labelledby='titulo-saldos'>
      <span id='titulo-saldos' className='etiqueta'>Tus saldos en belo</span>
      {saldos.error && <p className='aviso aviso--error'>{saldos.error}</p>}
      {saldos.cargando && !saldos.datos && <p className='cargando'>Leyendo tus saldos…</p>}
      {saldos.datos && saldos.datos.length === 0 && <p className='saldos__vacio'>Tu cuenta todavía no tiene saldo.</p>}
      <dl className='saldos__lista'>
        {visibles.map((s) => (
          <div key={s.cuenta} className='saldos__fila'>
            <dt className='saldos__cuenta'><Bandera moneda={s.moneda} />{describirCuenta(s.cuenta, s.moneda).nombre}</dt>
            <dd className='saldos__monto cifra'>{formatearMonto(s.disponible, s.moneda)}</dd>
          </div>
        ))}
        {alcancias.map((a) => {
          const rinde = tasaAnual(a.rendimiento);
          return (
            <div key={a.id} className='saldos__fila'>
              <dt className='saldos__cuenta'><Bandera moneda={a.moneda} />Alcancía {a.nombre ?? a.id}{rinde ? ` · rinde ${rinde} anual` : ""}</dt>
              <dd className='saldos__monto cifra'>{a.saldo != null && a.moneda ? formatearMonto(a.saldo, a.moneda) : "—"}</dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
};

// ─── Cuerpo: todo lo que depende del último cobro ────────────────────────────────────────────

interface PropsCuerpo {
  grupo: GrupoIngreso | undefined;
  pendientes: Operacion[];
  cotizacion: Cotizacion | null;
  alcancias: Alcancia[];
  porcentajeImpuestos: string | null;
}

const pedirCotizaciones = () => cuentaService.cotizaciones();

/** Se monta de nuevo con cada cobro (key = ingresoId): la explicación se pide una sola vez. */
const CuerpoResumen = ({ grupo, pendientes, cotizacion, alcancias, porcentajeImpuestos }: PropsCuerpo) => {
  const ingresoId = grupo?.ingresoId;
  const pedir = useCallback(
    () => (ingresoId ? explicacionesService.deIngreso(ingresoId) : Promise.resolve(null)),
    [ingresoId],
  );
  const explicacion = useConsulta(pedir, 10000, "No se pudo cargar la explicación del cobro.");
  // La propuesta de reparto del sobrante de este cobro, si el flujo la está esperando.
  const pedirFlujo = useCallback(
    () => (ingresoId ? flujosService.ver(`ingreso_${ingresoId}`).catch(() => null) : Promise.resolve(null)),
    [ingresoId],
  );
  const flujo = useConsulta(pedirFlujo, 5000);
  // Cotizaciones en la moneda de la cuenta (no la del mandato por defecto).
  const cotizaciones = useConsulta(pedirCotizaciones, 60000, "No pude leer las cotizaciones de belo.");
  const propuesta = flujo.datos?.fase === "reparto" ? flujo.datos.reparto : null;
  const cuantas = pendientes.length + (propuesta ? 1 : 0);
  const destacada = grupo && [...grupo.operaciones].sort((a, b) =>
    PREFERIDAS.indexOf(a.tipo) - PREFERIDAS.indexOf(b.tipo))[0];

  return (
    <>
      {grupo
        ? <PanelCobro grupo={grupo} esperan={cuantas} datos={explicacion.datos} error={explicacion.error}
                      propuesta={propuesta} porcentajeImpuestos={porcentajeImpuestos} />
        : <PanelSinCobros />}

      {/* Lo que sobró va primero: es la decisión más importante del cobro */}
      {propuesta
        ? <PanelPropuesta propuesta={propuesta} cuantas={cuantas} alcancias={alcancias} />
        : pendientes[0] && <PanelPendiente op={pendientes[0]} cuantas={pendientes.length} cotizacion={cotizacion} />}

      <div className='resumen__rejilla'>
        {grupo && destacada && (
          <PanelPorQue op={destacada} frase={explicacion.datos?.frases[destacada.id]} />
        )}
        <PanelSaldos alcancias={alcancias} monedaLocal={cotizaciones.datos?.moneda_local ?? cotizacion?.moneda_local ?? null} />
      </div>

      <CarruselCotizaciones datos={cotizaciones.datos} error={cotizaciones.error} cargando={cotizaciones.cargando} />
    </>
  );
};

// ─── Página ──────────────────────────────────────────────────────────────────────────────────

/** Pie de demo: con belo real, buscar depósitos y revisar; con el simulador, los controles de /demo. */
const PieDemo = () => {
  const salud = useConsulta(cuentaService.salud, 30000);
  const [ocupado, setOcupado] = useState<"buscar" | "revisar" | null>(null);
  const [mensaje, setMensaje] = useState<{ tipo: "ok" | "error"; texto: string } | null>(null);
  const real = salud.datos?.belo_modo === "mcp";

  const hacer = async (clave: "buscar" | "revisar", accion: () => Promise<string>) => {
    setOcupado(clave);
    setMensaje(null);
    try {
      setMensaje({ tipo: "ok", texto: await accion() });
    } catch (err) {
      setMensaje({ tipo: "error", texto: getErrorMessage(err, "No se pudo completar la acción.") });
    } finally {
      setOcupado(null);
    }
  };

  const buscar = () => hacer("buscar", async () => {
    const r = await demoService.revisarIngresos();
    return r.nuevos.length ? `${r.nuevos.length === 1 ? "1 depósito nuevo" : `${r.nuevos.length} depósitos nuevos`}: el agente ya lo está repartiendo.`
      : "No hay depósitos nuevos en belo.";
  });
  const revisar = () => hacer("revisar", async () => {
    const r = await demoService.verificar();
    if (!r.belo_respondio) return "belo no respondió. Lo vuelvo a revisar solo en unos segundos.";
    if (r.cerradas.length) return `Listo: ${r.cerradas.length === 1 ? "1 cosa quedó confirmada" : `${r.cerradas.length} cosas quedaron confirmadas`} en belo.`;
    return r.pendientes === 0 ? "Todo al día: no queda nada esperando en belo." : "Todavía no veo cambios en belo.";
  });

  return (
    <footer className='demo-pie'>
      <span className='demo-pie__texto'>Modo demo: simula lo que harías en belo</span>
      <div className='acciones'>
        {real ? (
          <>
            <button type='button' className='boton boton--primario boton--chico' disabled={ocupado !== null} onClick={() => void buscar()}>
              {ocupado === "buscar" ? "Buscando…" : "Buscar depósitos nuevos"}
            </button>
            <button type='button' className='boton boton--contorno boton--chico' disabled={ocupado !== null} onClick={() => void revisar()}>
              {ocupado === "revisar" ? "Revisando…" : "Revisar en belo ahora"}
            </button>
          </>
        ) : (
          <>
            <Link to='/demo' className='boton boton--primario boton--chico'>Simular un cobro</Link>
            <Link to='/demo' className='boton boton--contorno boton--chico'>Aprobar en belo</Link>
            <Link to='/demo' className='boton boton--contorno boton--chico'>Mover a la alcancía</Link>
          </>
        )}
        <Link to='/demo' className='boton boton--contorno boton--chico'>Abrir zona de demo</Link>
      </div>
      {mensaje && (
        <p className={`demo-pie__mensaje ${mensaje.tipo === "ok" ? "tono--hecho" : "tono--alerta"}`} role='status'>{mensaje.texto}</p>
      )}
    </footer>
  );
};

const ResumenPage = () => {
  const cotizacion = useConsulta(cuentaService.cotizacion, 60000);
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 200), 5000);
  const alcancias = useConsulta(cuentaService.alcancias, 30000);
  const reglas = useConsulta(reglasService.obtener);
  const [ofrecerBienvenida] = useState(() => !onboardingCompleto());

  const ops = operaciones.datos ?? [];
  // Lo más urgente primero: aprobar, después confirmar en belo, después mover a la alcancía.
  const pendientes = ops
    .filter((o) => ESPERAN_A_LA_PERSONA.includes(o.estado))
    .sort((a, b) => ESPERAN_A_LA_PERSONA.indexOf(a.estado) - ESPERAN_A_LA_PERSONA.indexOf(b.estado));
  const ultimo = agruparPorIngreso(ops)[0];

  return (
    <div className='pagina resumen'>
      {ofrecerBienvenida && (
        <section className='panel oferta-bienvenida' aria-labelledby='titulo-bienvenida'>
          <span className='oferta-bienvenida__brillo' aria-hidden='true' />
          <div className='oferta-bienvenida__texto'>
            <span className='oferta-bienvenida__meta'><span className='oferta-bienvenida__punto' aria-hidden='true' />5 pasos · unos 3 minutos</span>
            <h2 id='titulo-bienvenida' className='titulo-panel'>¿Primera vez? Armemos las reglas de BIA</h2>
            <p className='tarea__texto'>En cinco pasos le dices al agente qué puede hacer con tu plata, y lo pruebas antes de activarlo.</p>
          </div>
          <Link to='/bienvenida/1' className='boton boton--primario boton--flecha oferta-bienvenida__boton'>
            Empezar
            <svg className='boton__flecha' width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.4'
                 strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'><path d='M5 12h14M13 6l6 6-6 6' /></svg>
          </Link>
        </section>
      )}
      {operaciones.error && <p className='aviso aviso--error'>{operaciones.error}</p>}
      {operaciones.cargando && !operaciones.datos && <div className='panel-marca esqueleto esqueleto--alto' aria-label='Cargando tu resumen…' />}

      {operaciones.datos && (
        <CuerpoResumen key={ultimo?.ingresoId ?? "sin-cobros"} grupo={ultimo} pendientes={pendientes} cotizacion={cotizacion.datos}
                       alcancias={alcancias.datos ?? []} porcentajeImpuestos={reglas.datos?.ingresos.obligaciones?.length === 1 ? reglas.datos.ingresos.obligaciones[0].porcentaje : null} />
      )}

      <PieDemo />
    </div>
  );
};

export default ResumenPage;
