import { useState } from "react";
import { isAxiosError } from "axios";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import type { ContextoMes, FlujoVista, PropuestaReparto, RespuestaReparto } from "../../interfaces/flujo/flujo.interface";
import { flujosService } from "../../services/flujos.service";
import { formatearMonto, formatearMontoCorto, formatearPorcentaje } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";

interface Props {
  flujo: FlujoVista & { reparto: PropuestaReparto };
  alcancias: Alcancia[];
  alResponder: () => void;
}

const FUENTE: Record<PropuestaReparto["fuente"], string> = {
  llm: "Lo propone la IA: agente de reparto",
  persona: "Ajustado a lo que me pediste",
  anterior: "Mantengo la propuesta anterior",
  respaldo: "Plan de respaldo: la IA no respondió",
};

/** "5.00%" → "5%"; lo que no sea un porcentaje, tal cual. */
function tasa(valor: string): string {
  const numero = Number(valor.replace("%", "").trim());
  return Number.isFinite(numero) ? formatearPorcentaje(numero) : valor;
}

/** Lo que el agente tuvo en cuenta del mes, en frases. Vacío si el contexto no trae nada. */
function loQueTuveEnCuenta(contexto: ContextoMes | null): string[] {
  if (!contexto) return [];
  const frases: string[] = [];
  const faltan = contexto.cobros_habituales_que_faltan ?? [];
  if (faltan.length === 1) {
    const estimado = contexto.cobros_que_faltan_usd ? `, estimado ${formatearMontoCorto(contexto.cobros_que_faltan_usd, "USD")}` : "";
    frases.push(`Falta el cobro de ${faltan[0].cliente}${estimado}`);
  } else if (faltan.length > 1) {
    const estimado = contexto.cobros_que_faltan_usd ? ` (unos ${formatearMontoCorto(contexto.cobros_que_faltan_usd, "USD")} en total)` : "";
    frases.push(`Faltan los cobros de ${faltan.map((c) => c.cliente).join(", ")}${estimado}`);
  }
  for (const g of contexto.gastos_fijos_sin_pagar ?? []) {
    const nombre = g.comercio.replaceAll("_", " ");
    if (g.dias_restantes == null || contexto.dia_del_mes == null) frases.push(`${nombre} todavía no está pagado`);
    else if (g.dias_restantes < 0) frases.push(`${nombre} sigue sin pagar`);
    else if (g.dias_restantes === 0) frases.push(`${nombre} vence hoy`);
    else frases.push(`${nombre} vence el día ${contexto.dia_del_mes + g.dias_restantes}`);
  }
  // TODO: el contexto del reparto no trae los gastos que la persona ya pagó por su cuenta
  // ("Ya pagaste el gimnasio por tu cuenta"). Cuando la API los exponga, sumar esa frase.
  return frases.map((f) => f.charAt(0).toLocaleUpperCase("es") + f.slice(1));
}

/** Barra ahorro / cuenta. SVG con anchos por atributo: sin estilos inline. */
const BarraReparto = ({ porcentaje }: { porcentaje: number }) => {
  const ahorro = Math.min(Math.max(porcentaje, 0), 100);
  const hueco = ahorro > 0 && ahorro < 100 ? 1 : 0;
  return (
    <svg className='reparto-barra' viewBox='0 0 100 16' preserveAspectRatio='none' role='img'
         aria-label={`${formatearPorcentaje(ahorro)} a ahorro, ${formatearPorcentaje(100 - ahorro)} queda en tu cuenta`}>
      {ahorro > 0 && <rect className='reparto-barra__ahorro' x='0' y='0' width={ahorro - hueco} height='16' />}
      {ahorro < 100 && <rect className='reparto-barra__cuenta' x={ahorro + hueco} y='0' width={100 - ahorro - hueco} height='16' />}
    </svg>
  );
};

/** La propuesta de reparto del sobrante: aprobar, ajustar (porcentaje o mensaje) o rechazar. */
const PanelReparto = ({ flujo, alcancias, alResponder }: Props) => {
  const r = flujo.reparto;
  const [porcentaje, setPorcentaje] = useState("");
  const [mensaje, setMensaje] = useState("");
  const [enviando, setEnviando] = useState<RespuestaReparto["accion"] | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);

  const pct = Number(r.porcentaje_ahorro);
  const alcancia = alcancias.find((a) => a.id === r.alcancia)?.nombre ?? "de ahorro";
  const sinRondas = r.ronda >= r.max_rondas;
  const contexto = loQueTuveEnCuenta(r.contexto_mes);

  const responder = async (respuesta: RespuestaReparto) => {
    setEnviando(respuesta.accion);
    setAviso(null);
    try {
      await flujosService.responderReparto(flujo.thread_id, respuesta);
      setPorcentaje("");
      setMensaje("");
      alResponder();
    } catch (err) {
      if (isAxiosError(err) && err.response?.status === 409) {
        setAviso("Esta propuesta ya se decidió.");
        alResponder();
      } else {
        // 422 trae el detalle de la validación (p. ej. un porcentaje fuera de 0–100).
        setAviso(getErrorMessage(err, "No se pudo enviar tu respuesta. Intenta de nuevo."));
      }
    } finally {
      setEnviando(null);
    }
  };

  const ajustar = () => {
    if (porcentaje.trim()) return void responder({ accion: "ajustar", porcentaje_ahorro: porcentaje.trim().replace(",", ".") });
    if (mensaje.trim()) return void responder({ accion: "ajustar", mensaje: mensaje.trim() });
    setAviso("Escribe qué porcentaje guardar o dímelo con tus palabras.");
  };

  const ocupado = enviando !== null;
  const sobrante = formatearMonto(r.sobrante, r.moneda);
  const ahorro = formatearMonto(r.ahorro, r.moneda);
  const liquido = formatearMonto(r.liquido, r.moneda);

  return (
    <article className='reparto' aria-labelledby={`reparto-${flujo.thread_id}`}>
      <div className='reparto__panel'>
        <div className='reparto__principal'>
          <div className='reparto__cabecera'>
            <span className='etiqueta etiqueta--espera'>Lo que sobró</span>
            <span className='reparto__ronda'>Propuesta {r.ronda} de {r.max_rondas}</span>
          </div>
          <h2 id={`reparto-${flujo.thread_id}`} className='reparto__titulo'>
            <span className='solo-escritorio'>Te sobraron {sobrante}. ¿Cuánto guardo?</span>
            <span className='solo-movil'>Te sobraron {sobrante}. ¿Guardo {ahorro}?</span>
          </h2>
          <BarraReparto porcentaje={pct} />

          <div className='reparto__partes solo-escritorio'>
            <div className='reparto__parte'>
              <span className='reparto__destino reparto__destino--ahorro'>A tu alcancía {alcancia} · {formatearPorcentaje(pct)}</span>
              <strong className='reparto__monto cifra'>{ahorro}</strong>
              <span className='reparto__nota'>{r.rendimiento_alcancia ? `Rinde ${tasa(r.rendimiento_alcancia)} anual` : "Apartado para ahorrar"}</span>
            </div>
            <div className='reparto__parte'>
              <span className='reparto__destino'>Queda en tu cuenta · {formatearPorcentaje(100 - pct)}</span>
              <strong className='reparto__monto cifra'>{liquido}</strong>
              <span className='reparto__nota'>{r.rendimiento_liquido ? `Rinde ${tasa(r.rendimiento_liquido)} anual` : "Disponible cuando quieras"}</span>
            </div>
          </div>

          <div className='reparto__resumen-movil solo-movil'>
            <span className='reparto__destino--ahorro cifra'>Ahorro · {ahorro}</span>
            <span className='cifra'>Cuenta · {liquido}</span>
          </div>

          {r.razon && (
            <div className='reparto__porque-movil solo-movil'>
              <strong className='aprobar__rotulo'>Por qué</strong>
              <span>{r.razon}</span>
            </div>
          )}

          <div className='reparto__pct-movil solo-movil'>
            <label htmlFor={`pct-movil-${flujo.thread_id}`} className='reparto__etiqueta-campo'>Prefiero guardar el</label>
            <input id={`pct-movil-${flujo.thread_id}`} className='campo-pildora campo-pildora--chico cifra' inputMode='decimal'
                   value={porcentaje} placeholder={formatearPorcentaje(pct).replace("%", "")} disabled={ocupado || sinRondas}
                   onChange={(e) => setPorcentaje(e.target.value)} />
            <span className='reparto__etiqueta-campo'>%</span>
          </div>

          <div className='acciones reparto__acciones solo-escritorio'>
            <button type='button' className='boton boton--primario' disabled={ocupado} onClick={() => void responder({ accion: "aprobar" })}>
              {enviando === "aprobar" ? "Aprobando…" : "Aprobar"}
            </button>
            <button type='button' className='boton boton--negro' disabled={ocupado} onClick={() => void responder({ accion: "rechazar" })}>
              {enviando === "rechazar" ? "Rechazando…" : "Rechazar: déjalo en la cuenta"}
            </button>
          </div>
        </div>

        <div className='reparto__razones solo-escritorio'>
          {r.razon && (
            <div className='reparto__razon'>
              <span className='chip-ia'>
                <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
                     strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
                  <path d='M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z' />
                </svg>
                {FUENTE[r.fuente] ?? FUENTE.respaldo}
              </span>
              <p className='aprobar__texto'>“{r.razon}”</p>
            </div>
          )}
          {contexto.length > 0 && (
            <div className='reparto__contexto'>
              <strong className='aprobar__rotulo'>Lo que tuve en cuenta de tu mes</strong>
              <ul className='reparto__lista'>{contexto.map((f) => <li key={f}>{f}</li>)}</ul>
            </div>
          )}
          <div className='reparto__ajuste'>
            <strong className='reparto__ajuste-titulo'>¿Prefieres otra cosa? Ajústalo</strong>
            <div className='reparto__fila-pct'>
              <label htmlFor={`pct-${flujo.thread_id}`} className='reparto__etiqueta-campo'>Guardar el</label>
              <input id={`pct-${flujo.thread_id}`} className='campo-pildora campo-pildora--chico cifra' inputMode='decimal'
                     value={porcentaje} placeholder={formatearPorcentaje(pct).replace("%", "")} disabled={ocupado || sinRondas}
                     onChange={(e) => setPorcentaje(e.target.value)} />
              <span className='reparto__etiqueta-campo'>% de lo que sobró</span>
            </div>
            <label htmlFor={`msg-${flujo.thread_id}`} className='reparto__etiqueta-campo'>o dímelo con tus palabras</label>
            <input id={`msg-${flujo.thread_id}`} className='campo-pildora' maxLength={300} value={mensaje} disabled={ocupado || sinRondas}
                   placeholder='Este mes quiero guardar todo, el alquiler ya lo tengo' onChange={(e) => setMensaje(e.target.value)} />
            {sinRondas
              ? <p className='reparto__etiqueta-campo'>Llegaste al máximo de propuestas: aprueba o rechaza esta.</p>
              : (
                <button type='button' className='boton boton--contorno boton--chico reparto__pedir' disabled={ocupado} onClick={ajustar}>
                  {enviando === "ajustar" ? "Pidiendo…" : "Pedir otra propuesta"}
                </button>
              )}
          </div>
        </div>
      </div>

      {aviso && <p className='aviso aviso--error' role='alert'>{aviso}</p>}

      {/* Celular (reparto-movil.dc.html): Aprobar a ancho completo; Ajustar y Rechazar debajo */}
      <div className='reparto__acciones-movil solo-movil'>
        <button type='button' className='boton boton--primario' disabled={ocupado} onClick={() => void responder({ accion: "aprobar" })}>
          {enviando === "aprobar" ? "Aprobando…" : "Aprobar"}
        </button>
        <div className='reparto__fila-movil'>
          <button type='button' className='boton boton--contorno' disabled={ocupado || sinRondas} onClick={ajustar}>
            {enviando === "ajustar" ? "Ajustando…" : "Ajustar"}
          </button>
          <button type='button' className='boton boton--contorno' disabled={ocupado} onClick={() => void responder({ accion: "rechazar" })}>
            {enviando === "rechazar" ? "Rechazando…" : "Rechazar"}
          </button>
        </div>
      </div>
    </article>
  );
};

export default PanelReparto;
