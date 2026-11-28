import { useCallback } from "react";
import { Link } from "react-router-dom";
import VisualRepartoBar from "../../components/explicacion/VisualRepartoBar";
import { describirCuenta, ESPERAN_A_LA_PERSONA, ESTADOS, TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { Cotizacion } from "../../interfaces/cuenta/cuenta.interface";
import type { Explicacion, VisualReparto } from "../../interfaces/explicacion/explicacion.interface";
import type { EstadoOperacion, Operacion, TipoOperacion } from "../../interfaces/operacion/operacion.interface";
import { cuentaService } from "../../services/cuenta.service";
import { explicacionesService } from "../../services/explicaciones.service";
import { operacionesService } from "../../services/operaciones.service";
import { agruparPorIngreso, type GrupoIngreso } from "../../utils/agrupar";
import { equivalenteEnUsd, formatearHora, formatearMonto, formatearMontoCorto, nombreDestino } from "../../utils/formato";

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

/** "USD 75 a impuestos"; si la etiqueta ya trae la preposición ("A pesos"), no se repite. */
function aDonde(monto: string, moneda: string, etiqueta: string): string {
  const destino = etiqueta.toLocaleLowerCase("es");
  return `${formatearMontoCorto(monto, moneda)} ${destino.startsWith("a ") ? destino : `a ${destino}`}`;
}

// ─── Panel de marca: el último cobro con su reparto ──────────────────────────────────────────

interface PropsCobro {
  grupo: GrupoIngreso;
  esperan: number;
  datos: Explicacion | null;
  error: string | null;
}

const PanelCobro = ({ grupo, esperan, datos, error }: PropsCobro) => {
  const reparto = datos?.visuales.find((v): v is VisualReparto => v.tipo === "reparto");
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
              <Link to='/actividad' className='boton boton--primario'>Ver cada movimiento</Link>
              {esperan > 0 && <Link to='/aprobaciones' className='boton boton--negro'>Revisar lo pendiente</Link>}
            </div>
          </div>
          {reparto && <VisualRepartoBar visual={reparto} />}
        </div>

        {reparto && reparto.partes.length > 0 && (
          <ul className='franja' aria-label='Cómo quedó cada parte'>
            {reparto.partes.map((p) => {
              const info = ESTADOS[p.estado as EstadoOperacion];
              return (
                <li key={p.operacion_id} className='franja__dato'>
                  <strong className='franja__titulo'>{aDonde(p.monto, p.moneda, p.etiqueta)}</strong>
                  <em className={`franja__estado tono--${info?.tono ?? "neutro"}`}>{info?.texto ?? p.estado}</em>
                </li>
              );
            })}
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

const PanelPendiente = ({ op, cuantas, cotizacion }: { op: Operacion; cuantas: number; cotizacion: Cotizacion | null }) => {
  const etiqueta = ETIQUETA_ESPERA[op.estado] ?? { texto: "Espera tu OK", clase: "etiqueta--espera" };
  const usd = cotizacion && op.moneda === cotizacion.moneda_local ? equivalenteEnUsd(op.monto, cotizacion.tasa) : null;
  return (
    <section className='panel pendiente-resumen' aria-live='polite' aria-labelledby='titulo-pendiente'>
      <div className='pendiente-resumen__texto'>
        <span className={`etiqueta ${etiqueta.clase}`}>{etiqueta.texto}</span>
        <h2 id='titulo-pendiente' className='titulo-panel'>{TIPOS[op.tipo]} a {nombreDestino(op.destino)}</h2>
        <p className='pendiente-resumen__detalle'>
          <span className='cifra'>{formatearMonto(op.monto, op.moneda)}</span>
          {usd && <span className='cifra'> ({usd})</span>}. {op.motivo}
        </p>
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

const PanelPorQue = ({ op, frase, otras }: { op: Operacion; frase?: string; otras: number }) => (
  <section className='panel porque' aria-labelledby='titulo-porque'>
    <span id='titulo-porque' className='etiqueta'>Por qué lo hizo</span>
    <p className='porque__cita'>“{frase ?? op.motivo}”</p>
    <p className='porque__meta cifra'>
      {TIPOS[op.tipo]} · {formatearMonto(op.monto, op.moneda)} · {formatearHora(op.creado_en)}
    </p>
    <Link to='/actividad' className='enlace'>
      {otras > 0 ? `Ver las otras ${otras} ${otras === 1 ? "decisión" : "decisiones"}` : "Ver la actividad"}
    </Link>
  </section>
);

const PanelSaldos = () => {
  const saldos = useConsulta(cuentaService.saldos, 10000, "No se pudieron leer tus saldos en belo.");
  return (
    <section className='panel saldos' aria-labelledby='titulo-saldos'>
      <span id='titulo-saldos' className='etiqueta'>Tus saldos</span>
      {saldos.error && <p className='aviso aviso--error'>{saldos.error}</p>}
      {saldos.cargando && !saldos.datos && <p className='cargando'>Leyendo tus saldos…</p>}
      {saldos.datos && saldos.datos.length === 0 && <p className='saldos__vacio'>Tu cuenta todavía no tiene saldo.</p>}
      <dl className='saldos__lista'>
        {(saldos.datos ?? []).map((s) => (
          <div key={s.cuenta} className='saldos__fila'>
            <dt className='saldos__cuenta'>{describirCuenta(s.cuenta, s.moneda).nombre}</dt>
            <dd className='saldos__monto cifra'>{formatearMonto(s.disponible, s.moneda)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
};

// ─── Cuerpo: todo lo que depende del último cobro ────────────────────────────────────────────

interface PropsCuerpo {
  grupo: GrupoIngreso | undefined;
  pendientes: Operacion[];
  cotizacion: Cotizacion | null;
}

/** Se monta de nuevo con cada cobro (key = ingresoId): la explicación se pide una sola vez. */
const CuerpoResumen = ({ grupo, pendientes, cotizacion }: PropsCuerpo) => {
  const ingresoId = grupo?.ingresoId;
  const pedir = useCallback(
    () => (ingresoId ? explicacionesService.deIngreso(ingresoId) : Promise.resolve(null)),
    [ingresoId],
  );
  const explicacion = useConsulta(pedir, 10000, "No se pudo cargar la explicación del cobro.");
  const destacada = grupo && [...grupo.operaciones].sort((a, b) =>
    PREFERIDAS.indexOf(a.tipo) - PREFERIDAS.indexOf(b.tipo))[0];

  return (
    <>
      {grupo
        ? <PanelCobro grupo={grupo} esperan={pendientes.length} datos={explicacion.datos} error={explicacion.error} />
        : <PanelSinCobros />}

      {pendientes[0] && <PanelPendiente op={pendientes[0]} cuantas={pendientes.length} cotizacion={cotizacion} />}

      <div className='resumen__rejilla'>
        {grupo && destacada && (
          <PanelPorQue op={destacada} frase={explicacion.datos?.frases[destacada.id]} otras={grupo.operaciones.length - 1} />
        )}
        <PanelSaldos />
      </div>
    </>
  );
};

// ─── Página ──────────────────────────────────────────────────────────────────────────────────

const ResumenPage = () => {
  const cotizacion = useConsulta(cuentaService.cotizacion, 60000);
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 200), 5000);

  const ops = operaciones.datos ?? [];
  // Lo más urgente primero: aprobar, después confirmar en belo, después mover a la alcancía.
  const pendientes = ops
    .filter((o) => ESPERAN_A_LA_PERSONA.includes(o.estado))
    .sort((a, b) => ESPERAN_A_LA_PERSONA.indexOf(a.estado) - ESPERAN_A_LA_PERSONA.indexOf(b.estado));
  const ultimo = agruparPorIngreso(ops)[0];

  return (
    <div className='pagina resumen'>
      {operaciones.error && <p className='aviso aviso--error'>{operaciones.error}</p>}
      {operaciones.cargando && !operaciones.datos && <div className='panel-marca esqueleto esqueleto--alto' aria-label='Cargando tu resumen…' />}

      {operaciones.datos && (
        <CuerpoResumen key={ultimo?.ingresoId ?? "sin-cobros"} grupo={ultimo} pendientes={pendientes} cotizacion={cotizacion.datos} />
      )}

      <footer className='demo-pie'>
        <span className='demo-pie__texto'>Modo demo</span>
        <div className='acciones'>
          <Link to='/demo' className='boton boton--primario boton--chico'>Simular un cobro</Link>
          <Link to='/demo' className='boton boton--contorno boton--chico'>Aprobar en belo</Link>
          <Link to='/demo' className='boton boton--contorno boton--chico'>Mover a la alcancía</Link>
        </div>
      </footer>
    </div>
  );
};

export default ResumenPage;
