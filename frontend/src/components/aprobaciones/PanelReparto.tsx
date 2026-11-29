import { useState } from "react";
import { isAxiosError } from "axios";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import type { AsignacionBolsillo, ContextoMes, FlujoVista, PropuestaReparto, RespuestaReparto } from "../../interfaces/flujo/flujo.interface";
import { flujosService } from "../../services/flujos.service";
import { formatearMonto, formatearMontoCorto, formatearPorcentaje } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";
import { AroBolsillo } from "../mandato/Bolsillos";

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
  return frases.map((f) => f.charAt(0).toLocaleUpperCase("es") + f.slice(1));
}

/** Barra con un tramo por bolsillo y uno para la cuenta. SVG con anchos por atributo: sin estilos inline. */
const BarraReparto = ({ tramos, total, etiqueta }: {
  tramos: { clave: string; valor: number; clase: string }[]; total: number; etiqueta: string;
}) => {
  const visibles = total > 0 ? tramos.filter((t) => t.valor > 0) : [];
  const anchos = visibles.map((t) => (t.valor / total) * 100);
  const inicios = anchos.map((_, i) => anchos.slice(0, i).reduce((s, a) => s + a, 0));
  return (
    <svg className='reparto-barra' viewBox='0 0 100 16' preserveAspectRatio='none' role='img' aria-label={etiqueta}>
      {visibles.map((t, i) => (
        <rect key={t.clave} className={t.clase} x={inicios[i]} y='0' height='16'
              width={Math.max(anchos[i] - (i < visibles.length - 1 ? 0.8 : 0), 0)} />
      ))}
    </svg>
  );
};

/** "Meta 1.500 USD · faltan 1.200 USD · te sugiero 200 USD al mes" (o lo que tenga hoy si no hay meta). */
function lineaMeta(a: AsignacionBolsillo, moneda: string): string {
  if (!a.meta) {
    const [saldo, monedaSaldo] = (a.saldo ?? "").split(" ");
    return saldo ? `Hoy tiene ${formatearMontoCorto(saldo, monedaSaldo ?? moneda)} · sin meta` : "Sin meta";
  }
  const [monto, monedaMeta] = a.meta.split(" ");
  const partes = [`Meta ${formatearMontoCorto(monto, monedaMeta ?? moneda)}`];
  if (a.falta != null) partes.push(Number(a.falta) > 0 ? `faltan ${formatearMontoCorto(a.falta, moneda)}` : "meta cumplida");
  if (a.sugerido_mensual && Number(a.sugerido_mensual) > 0) partes.push(`te sugiero ${formatearMontoCorto(a.sugerido_mensual, moneda)} al mes`);
  return partes.join(" · ");
}

const montoValido = (texto: string) => /^\d+([.,]\d{1,2})?$/.test(texto.trim());
const aNumero = (texto: string) => Number(texto.trim().replace(",", ".")) || 0;

/** La propuesta de reparto del sobrante: aprobar, ajustar (montos, porcentaje o mensaje) o rechazar. */
const PanelReparto = ({ flujo, alResponder }: Props) => {
  const r = flujo.reparto;
  const [porcentaje, setPorcentaje] = useState("");
  const [mensaje, setMensaje] = useState("");
  const [editados, setEditados] = useState<{ ronda: number; montos: Record<string, string> }>({ ronda: r.ronda, montos: {} });
  const [enviando, setEnviando] = useState<RespuestaReparto["accion"] | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);

  // Lo editado vale para esta propuesta; cuando llega otra ronda, se parte de cero.
  const montos = editados.ronda === r.ronda ? editados.montos : {};
  const asignaciones = r.asignaciones ?? [];
  const valorDe = (a: AsignacionBolsillo) => montos[a.bolsillo] ?? a.monto;
  const cambiados = asignaciones.some((a) => montos[a.bolsillo] !== undefined && aNumero(montos[a.bolsillo]) !== Number(a.monto));
  const invalidos = asignaciones.some((a) => !montoValido(valorDe(a)));
  // Solo para mostrar mientras edita: el backend valida la suma contra su propio cálculo del sobrante.
  const totalBolsillos = asignaciones.reduce((s, a) => s + aNumero(valorDe(a)), 0);
  const sobranteNum = Number(r.sobrante);
  const liquidoNum = cambiados ? sobranteNum - totalBolsillos : Number(r.liquido);
  const seExcede = liquidoNum < -0.000001;
  const sinRondas = r.ronda >= r.max_rondas;
  const contexto = loQueTuveEnCuenta(r.contexto_mes);

  const responder = async (respuesta: RespuestaReparto) => {
    setEnviando(respuesta.accion);
    setAviso(null);
    try {
      await flujosService.responderReparto(flujo.thread_id, respuesta);
      setPorcentaje("");
      setMensaje("");
      setEditados({ ronda: r.ronda, montos: {} });
      alResponder();
    } catch (err) {
      if (isAxiosError(err) && err.response?.status === 409) {
        setAviso("Esta propuesta ya se decidió.");
        alResponder();
      } else {
        // 422 trae el detalle de la validación (p. ej. montos inválidos).
        setAviso(getErrorMessage(err, "No se pudo enviar tu respuesta. Intenta de nuevo."));
      }
    } finally {
      setEnviando(null);
    }
  };

  const usarMisMontos = () => {
    if (invalidos) return setAviso("Escribe cada monto como un número, con hasta 2 decimales.");
    if (seExcede) return setAviso(`Entre tus bolsillos pasas lo que sobró (${formatearMonto(r.sobrante, r.moneda)}).`);
    void responder({
      accion: "ajustar",
      montos: Object.fromEntries(asignaciones.map((a) => [a.bolsillo, valorDe(a).trim().replace(",", ".")])),
    });
  };

  const ajustar = () => {
    if (cambiados) return usarMisMontos();
    if (porcentaje.trim()) return void responder({ accion: "ajustar", porcentaje_ahorro: porcentaje.trim().replace(",", ".") });
    if (mensaje.trim()) return void responder({ accion: "ajustar", mensaje: mensaje.trim() });
    setAviso("Cambia los montos, escribe un porcentaje o dímelo con tus palabras.");
  };

  const ocupado = enviando !== null;
  const sobrante = formatearMonto(r.sobrante, r.moneda);
  const tramos = [
    ...asignaciones.map((a, i) => ({ clave: a.bolsillo, valor: aNumero(valorDe(a)),
                                     clase: `reparto-barra__bolsillo bolsillo--c${(i % 6) + 1}` })),
    { clave: "cuenta", valor: Math.max(liquidoNum, 0), clase: "reparto-barra__cuenta" },
  ];
  const etiquetaBarra = [
    ...asignaciones.map((a) => `${a.nombre}: ${formatearMonto(aNumero(valorDe(a)), r.moneda)}`),
    `en tu cuenta: ${formatearMonto(Math.max(liquidoNum, 0), r.moneda)}`,
  ].join(", ");

  const botonAprobar = cambiados ? (
    <button type='button' className='boton boton--primario' disabled={ocupado || sinRondas} onClick={usarMisMontos}>
      {enviando === "ajustar" ? "Aplicando…" : "Usar mis montos"}
    </button>
  ) : (
    <button type='button' className='boton boton--primario' disabled={ocupado} onClick={() => void responder({ accion: "aprobar" })}>
      {enviando === "aprobar" ? "Aprobando…" : "Aprobar"}
    </button>
  );

  return (
    <article className='reparto' aria-labelledby={`reparto-${flujo.thread_id}`}>
      <div className='reparto__panel'>
        <div className='reparto__principal'>
          <div className='reparto__cabecera'>
            <span className='etiqueta etiqueta--espera'>Lo que sobró</span>
            <span className='reparto__ronda'>Propuesta {r.ronda} de {r.max_rondas}</span>
          </div>
          <h2 id={`reparto-${flujo.thread_id}`} className='reparto__titulo'>
            Te sobraron {sobrante}. Así lo repartiría entre tus bolsillos
          </h2>
          <BarraReparto tramos={tramos} total={Math.max(sobranteNum, totalBolsillos)} etiqueta={etiquetaBarra} />

          <ul className='reparto__bolsillos'>
            {asignaciones.map((a, i) => {
              const valor = valorDe(a);
              return (
                <li key={a.bolsillo} className={`reparto__bolsillo ${montos[a.bolsillo] !== undefined ? "reparto__bolsillo--editado" : ""}`}>
                  <AroBolsillo nombre={a.nombre} avance={a.avance != null ? Number(a.avance) / 100 : null} color={(i % 6) + 1} />
                  <span className='reparto__bolsillo-textos'>
                    <strong className='reparto__bolsillo-nombre'>{a.nombre}</strong>
                    <span className='reparto__nota'>{lineaMeta(a, r.moneda)}</span>
                  </span>
                  <label className='reparto__bolsillo-monto'>
                    <span className='sr-only'>Monto para {a.nombre}, en {r.moneda}</span>
                    <input className={`campo-pildora campo-pildora--chico cifra ${montoValido(valor) ? "" : "campo-pildora--falta"}`}
                           inputMode='decimal' value={valor} disabled={ocupado || sinRondas}
                           onChange={(e) => setEditados({ ronda: r.ronda, montos: { ...montos, [a.bolsillo]: e.target.value } })} />
                    <span className='reparto__moneda'>{r.moneda}</span>
                  </label>
                </li>
              );
            })}
            <li className='reparto__bolsillo reparto__bolsillo--cuenta'>
              <span className='reparto__cuenta-icono' aria-hidden='true'>
                <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
                     strokeLinecap='round' strokeLinejoin='round'>
                  <rect x='3' y='6' width='18' height='13' rx='3' /><path d='M3 10h18M16 15h2' />
                </svg>
              </span>
              <span className='reparto__bolsillo-textos'>
                <strong className='reparto__bolsillo-nombre'>Queda en tu cuenta</strong>
                <span className='reparto__nota'>
                  {r.rendimiento_liquido ? `Rinde ${tasa(r.rendimiento_liquido)} anual y queda disponible` : "Disponible para imprevistos"}
                </span>
              </span>
              <strong className={`reparto__monto reparto__monto--cuenta cifra ${seExcede ? "reparto__monto--excede" : ""}`}>
                {seExcede ? `− ${formatearMonto(-liquidoNum, r.moneda)}` : formatearMonto(liquidoNum, r.moneda)}
              </strong>
            </li>
          </ul>
          {cambiados && (
            <p className='reparto__nota' role='status'>
              {seExcede ? "Pasas lo que sobró: baja algún monto. " : "Cambiaste los montos: úsalos y te muestro la propuesta con ellos para aprobarla. "}
              <button type='button' className='reparto__deshacer' onClick={() => setEditados({ ronda: r.ronda, montos: {} })}>
                Volver a mi propuesta
              </button>
            </p>
          )}

          {r.razon && (
            <div className='reparto__porque-movil solo-movil'>
              <strong className='aprobar__rotulo'>Por qué</strong>
              <span>{r.razon}</span>
            </div>
          )}

          <div className='acciones reparto__acciones solo-escritorio'>
            {botonAprobar}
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
            <p className='reparto__etiqueta-campo'>Cambia el monto de cada bolsillo, o:</p>
            <div className='reparto__fila-pct'>
              <label htmlFor={`pct-${flujo.thread_id}`} className='reparto__etiqueta-campo'>Poner el</label>
              <input id={`pct-${flujo.thread_id}`} className='campo-pildora campo-pildora--chico cifra' inputMode='decimal'
                     value={porcentaje} placeholder={formatearPorcentaje(r.porcentaje_ahorro).replace("%", "")} disabled={ocupado || sinRondas}
                     onChange={(e) => setPorcentaje(e.target.value)} />
              <span className='reparto__etiqueta-campo'>% de lo que sobró en mis bolsillos</span>
            </div>
            <label htmlFor={`msg-${flujo.thread_id}`} className='reparto__etiqueta-campo'>o dímelo con tus palabras</label>
            <input id={`msg-${flujo.thread_id}`} className='campo-pildora' maxLength={300} value={mensaje} disabled={ocupado || sinRondas}
                   placeholder='Este mes prioriza el viaje y deja algo en la cuenta' onChange={(e) => setMensaje(e.target.value)} />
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

      {/* Celular: Aprobar (o usar mis montos) a ancho completo; Rechazar debajo */}
      <div className='reparto__acciones-movil solo-movil'>
        {botonAprobar}
        <div className='reparto__fila-movil'>
          <button type='button' className='boton boton--contorno' disabled={ocupado} onClick={() => void responder({ accion: "rechazar" })}>
            {enviando === "rechazar" ? "Rechazando…" : "Rechazar"}
          </button>
        </div>
      </div>
    </article>
  );
};

export default PanelReparto;
