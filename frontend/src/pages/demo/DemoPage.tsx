import { useState } from "react";
import { Link } from "react-router-dom";
import { isAxiosError } from "axios";
import Bandera from "../../components/shared/Bandera";
import { TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { ModoFalla } from "../../interfaces/demo/demo.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import { cuentaService } from "../../services/cuenta.service";
import { demoService } from "../../services/demo.service";
import { operacionesService } from "../../services/operaciones.service";
import { formatearHora, formatearMonto, nombreDestino } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";

type Mensaje = { tipo: "ok" | "error"; texto: string } | null;

/** Solo se abre un link de Belo si es https: viene de la API, pero se valida igual. */
function linkSeguro(valor: unknown): string | null {
  return typeof valor === "string" && valor.startsWith("https://") ? valor : null;
}

function instruccionDe(op: Operacion): { texto?: unknown; alcancia_id?: unknown; monto?: unknown } {
  return (op.resultado?.instruccion ?? {}) as { texto?: unknown; alcancia_id?: unknown; monto?: unknown };
}

type Falla = "" | "caida_antes" | "timeout_despues";

/** Las fallas que puede simular belo, como los botones de una opción del mandato. */
const FALLAS: { valor: Falla; texto: string; ayuda: string }[] = [
  { valor: "", texto: "Funciona normal", ayuda: "belo responde como siempre." },
  { valor: "caida_antes", texto: "belo no responde", ayuda: "La próxima operación no llega a belo: no se procesa." },
  { valor: "timeout_despues", texto: "Procesa sin responder", ayuda: "belo hace la operación pero no contesta: el agente la verifica y no la repite." },
];

/** De a cuánto sube el − / + del monto: la mitad de la potencia de 10 (1000 → 500), como en el mandato. */
function paso(valor: number): number {
  if (!Number.isFinite(valor) || valor <= 0) return 1;
  return Math.max(1, 10 ** Math.floor(Math.log10(valor)) / 2);
}

/** "Conversión a ARS", "Pago a streaming plus", "Impuestos a tu alcancía". */
function queEs(op: Operacion): string {
  // Lo que Valentina mueve a mano siempre va a una alcancía (el destino es su id).
  const destino = op.estado === "esperando_persona" || /^\d+$/.test(op.destino) ? "tu alcancía" : nombreDestino(op.destino);
  return `${TIPOS[op.tipo]} ${op.tipo === "conversion" ? `a ${op.moneda_destino ?? "tu moneda"}` : `a ${destino}`}`;
}

const DemoPage = () => {
  const salud = useConsulta(cuentaService.salud, 15000, "El backend no responde.");
  const enBelo = useConsulta(async () => (await operacionesService.listar(undefined, 300))
    .filter((o) => o.estado === "esperando_confirmacion" || o.estado === "esperando_persona"), 4000);
  const simulado = salud.datos?.belo_modo === "simulado";

  const [cliente, setCliente] = useState("Estudio Norte");
  const [monto, setMonto] = useState("1000.00");
  const [falla, setFalla] = useState<Falla>("");
  const [confirmarReinicio, setConfirmarReinicio] = useState(false);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [mensaje, setMensaje] = useState<Mensaje>(null);

  const accion = async (clave: string, hacer: () => Promise<string>) => {
    setOcupado(clave);
    setMensaje(null);
    try {
      setMensaje({ tipo: "ok", texto: await hacer() });
      void enBelo.recargar();
    } catch (err) {
      const real = isAxiosError(err) && err.response?.status === 501;
      setMensaje({ tipo: "error", texto: real
        ? "Con Belo real esto lo hace una persona de verdad (depositar o confirmar en la app)."
        : getErrorMessage(err, "No se pudo completar la acción.") });
    } finally {
      setOcupado(null);
    }
  };

  const llegaCobro = () => accion("cobro", async () => {
    const r = await demoService.ingreso({ cliente, monto });
    return r.aviso ?? `Llegó el cobro de ${cliente}. El agente ya lo está repartiendo.`;
  });

  const revisar = () => accion("revisar", async () => {
    const r = await demoService.revisarIngresos();
    return r.nuevos.length ? `${r.nuevos.length} depósito(s) nuevo(s): el agente los está repartiendo.`
      : "No hay depósitos nuevos en Belo.";
  });

  const verificar = () => accion("verificar", async () => {
    const r = await demoService.verificar();
    if (!r.belo_respondio) return "Belo no respondió; lo vuelvo a revisar solo en unos segundos.";
    const cerradas = r.cerradas.length;
    return cerradas
      ? `${cerradas} operación(es) confirmada(s) en Belo. El agente sigue solo.`
      : r.pendientes === 0 ? "Todo al día: no queda nada esperando en belo."
        : `Todavía no veo cambios en belo. ${r.pendientes === 1 ? "Sigue 1 esperando" : `Siguen ${r.pendientes} esperando`}.`;
  });

  const aprobarEnBelo = (op: Operacion, aprobar: boolean) => accion(op.id, async () => {
    const id = op.resultado?.id_belo;
    if (typeof id !== "string") throw new Error("La operación no tiene una transacción de Belo.");
    await demoService.aprobarEnBelo(id, aprobar);
    return aprobar ? "Confirmado en Belo. El agente sigue solo." : "Rechazado en Belo: no se movió dinero.";
  });

  const moverAAlcancia = (op: Operacion) => accion(op.id, async () => {
    const paso = instruccionDe(op);
    if (typeof paso.alcancia_id !== "string") throw new Error("La operación no indica a qué alcancía mover.");
    await demoService.moverAAlcancia(paso.alcancia_id, typeof paso.monto === "string" ? paso.monto : op.monto);
    return "Movido a la alcancía. El agente ya lo verificó.";
  });

  const aplicarFalla = () => accion("falla", async () => {
    await demoService.fallas((falla || null) as ModoFalla);
    return falla ? "La próxima operación en Belo va a fallar una vez." : "Fallas desactivadas.";
  });

  const reiniciar = () => accion("reiniciar", async () => {
    const r = await demoService.reiniciar();
    setConfirmarReinicio(false);
    return r.saldos_reiniciados ? "Demo reiniciada: saldos de la semilla y base vacía."
      : "Base reiniciada. Los saldos de Belo real no se tocan.";
  });

  const pasoEnBelo = (op: Operacion) => {
    const link = linkSeguro(op.resultado?.link);
    const vence = op.resultado?.vence_aprobacion;
    const texto = instruccionDe(op).texto;
    if (op.estado === "esperando_persona") {
      return simulado ? (
        <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void moverAAlcancia(op)}>
          Mover a la alcancía
        </button>
      ) : <span className='demo__ayuda'>{typeof texto === "string" ? texto : "Muévelo a tu alcancía desde la app de Belo."}</span>;
    }
    if (simulado) {
      return (
        <>
          <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void aprobarEnBelo(op, true)}>
            Confirmar
          </button>
          <button type='button' className='boton boton--fantasma' disabled={ocupado !== null} onClick={() => void aprobarEnBelo(op, false)}>
            Rechazar
          </button>
        </>
      );
    }
    return (
      <>
        {link
          ? <a className='boton boton--contorno' href={link} target='_blank' rel='noopener noreferrer'>Confirmar en Belo</a>
          : <span className='demo__ayuda'>Confírmalo en la app de Belo.</span>}
        {typeof vence === "string" && <span className='demo__ayuda'>Vence a las {formatearHora(vence)}</span>}
      </>
    );
  };

  const n = Number(monto.replace(",", "."));
  const moverMonto = (signo: 1 | -1) => {
    const base = Number.isFinite(n) && n > 0 ? n : 0;
    setMonto(Math.max(0, Math.round((base + signo * paso(base || 10)) * 100) / 100).toFixed(2));
  };
  const fallaElegida = FALLAS.find((f) => f.valor === falla) ?? FALLAS[0];
  const estadoConexion = salud.error ? "El backend no responde"
    : !salud.datos ? "Conectando…"
    : !salud.datos.grafo_conectado ? "Agentes sin conectar: el flujo es provisional"
      : simulado ? "Agentes conectados · Simulador de belo" : "Agentes conectados · belo real";

  return (
    <div className='pagina demo-pagina'>
      <div className='encabezado-fila'>
        <header className='encabezado'>
          <h1 className='encabezado__titulo'>Zona de demo</h1>
          <p className='encabezado__bajada'>
            {simulado
              ? "Lo que en la realidad haría una persona: un cliente que paga, Valentina que confirma en belo o que mueve plata a su alcancía."
              : "Con belo real, lo hace Valentina en la app: depositar, confirmar y mover a la alcancía. Desde aquí se le avisa al agente."}
          </p>
        </header>
        <span className={`conexion encabezado-fila__accion ${salud.datos?.grafo_conectado && !salud.error ? "conexion--ok" : "conexion--espera"}`} role='status'>
          {estadoConexion}
        </span>
      </div>

      {mensaje && <p className={`aviso ${mensaje.tipo === "ok" ? "aviso--exito" : "aviso--error"}`} role='status'>{mensaje.texto}</p>}

      <div className='mandato__columnas'>
        <div className='mandato__bloques'>
          {/* ── Llega un cobro ── */}
          <section className='panel bloque-mandato' aria-labelledby='demo-cobro'>
            <h2 id='demo-cobro' className='bloque-mandato__titulo'>Llega un cobro</h2>
            <p className='bloque-mandato__bajada'>
              {simulado
                ? "Un cliente paga en dólares. En el simulador, el cobro se dispara desde aquí."
                : "Un cliente (o alguien del equipo) deposita USDT en la cuenta de belo. El agente lo encuentra solo cada pocos segundos, o al tocar «Buscar depósitos en belo»."}
            </p>
            {simulado && (
              <div className='reglas'>
                <div className='desplegable demo__tarjeta'>
                  <div className='regla__cabeza demo__tarjeta-cabeza'>
                    <span className='regla__icono' aria-hidden='true'>
                      <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
                           strokeLinecap='round' strokeLinejoin='round'><circle cx='12' cy='8' r='4' /><path d='M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6' /></svg>
                    </span>
                    <label className='campo-mandato demo__campo'>
                      <span className='regla__titulo'>Quién te paga</span>
                      <input className='campo-pildora' value={cliente} onChange={(e) => setCliente(e.target.value)} maxLength={100} />
                      <span className='regla__significado'>Así aparece el cobro en tu resumen.</span>
                    </label>
                  </div>
                </div>
                <div className='desplegable demo__tarjeta'>
                  <div className='regla__cabeza demo__tarjeta-cabeza'>
                    <span className='regla__icono' aria-hidden='true'>
                      <Bandera moneda='USD' tamano={22} />
                    </span>
                    <div className='campo-mandato demo__campo'>
                      <label htmlFor='demo-monto' className='regla__titulo'>Cuánto te paga</label>
                      <div className='paso-a-paso'>
                        <button type='button' className='paso-a-paso__boton' aria-label='Bajar el monto' onClick={() => moverMonto(-1)}>−</button>
                        <input id='demo-monto' className='campo-pildora campo-pildora--monto cifra paso-a-paso__campo' inputMode='decimal'
                               value={monto} onChange={(e) => setMonto(e.target.value)} />
                        <button type='button' className='paso-a-paso__boton' aria-label='Subir el monto' onClick={() => moverMonto(1)}>+</button>
                      </div>
                      <span className='regla__significado'>
                        {Number.isFinite(n) && n > 0 ? `${formatearMonto(n, "USD")} en tu cuenta en dólares.` : "Pon un monto en dólares."}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            )}
            <div className='acciones'>
              {simulado && (
                <button type='button' className='boton boton--primario' disabled={ocupado !== null || !cliente || !monto} onClick={() => void llegaCobro()}>
                  {ocupado === "cobro" ? "Enviando…" : "Simular un cobro"}
                </button>
              )}
              <button type='button' className={`boton ${simulado ? "boton--contorno" : "boton--primario"}`} disabled={ocupado !== null}
                      onClick={() => void revisar()}>
                {ocupado === "revisar" ? "Buscando…" : "Buscar depósitos en belo"}
              </button>
              <Link to='/actividad' className='boton boton--fantasma'>Ver cómo lo repartió →</Link>
            </div>
          </section>

          {/* ── Lo que Valentina hace en belo ── */}
          <section className='panel bloque-mandato bloque-mandato--gastos' aria-labelledby='demo-belo'>
            <div className='bloque-mandato__encabezado'>
              <h2 id='demo-belo' className='bloque-mandato__titulo'>Lo que Valentina hace en belo</h2>
              <span className='bloque-mandato__cuenta'>
                {enBelo.datos ? `${enBelo.datos.length} ${enBelo.datos.length === 1 ? "pendiente" : "pendientes"}` : ""}
              </span>
            </div>
            <p className='bloque-mandato__bajada'>Confirmar en belo o mover plata a una alcancía: lo que el agente no puede hacer por ella.</p>
            {enBelo.datos && enBelo.datos.length === 0 && (
              <p className='campo-mandato__ayuda'>Nada espera confirmación en belo ni un movimiento a la alcancía.</p>
            )}
            <ul className='gastos-tarjetas'>
              {(enBelo.datos ?? []).map((op) => {
                const vence = op.resultado?.vence_aprobacion;
                return (
                  <li key={op.id} className='desplegable demo__tarea'>
                    <div className='gasto__cabeza demo__tarea-cabeza'>
                      <span className={`gasto__inicial ${op.estado === "esperando_persona" ? "gasto__inicial--p2" : ""}`} aria-hidden='true'>
                        {TIPOS[op.tipo].charAt(0)}
                      </span>
                      <span className='gasto__textos'>
                        <span className='gasto__nombre'>{queEs(op)}</span>
                        <span className='gasto__destino'>
                          <span className='gasto__punto' aria-hidden='true' />
                          {op.estado === "esperando_persona" ? "Muévelo a tu alcancía" : "Confírmalo en belo"}
                          {typeof vence === "string" && ` · vence a las ${formatearHora(vence)}`}
                        </span>
                      </span>
                      <span className='gasto__derecha'>
                        <span className='gasto__monto cifra'>
                          <Bandera moneda={op.moneda} tamano={18} />
                          {formatearMonto(op.monto, op.moneda)}
                        </span>
                      </span>
                    </div>
                    <div className='gasto__pie demo__tarea-pie'>{pasoEnBelo(op)}</div>
                  </li>
                );
              })}
            </ul>
            {!simulado && (
              <div className='acciones'>
                <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void verificar()}>
                  {ocupado === "verificar" ? "Revisando…" : "Ya lo hice: revisar en belo"}
                </button>
                <span className='campo-mandato__ayuda'>El agente también lo revisa solo cada pocos segundos.</span>
              </div>
            )}
          </section>

          {/* ── belo falla ── */}
          {simulado && (
            <section className='panel bloque-mandato' aria-labelledby='demo-falla'>
              <h2 id='demo-falla' className='bloque-mandato__titulo'>belo falla</h2>
              <p className='bloque-mandato__bajada'>Para mostrar que nada se paga dos veces y que lo dudoso se verifica.</p>
              <div className='campo-mandato'>
                <span className='campo-mandato__etiqueta'>La próxima operación</span>
                <div className='segmentado' role='radiogroup' aria-label='Qué hace belo con la próxima operación'>
                  {FALLAS.map((f) => (
                    <button key={f.valor || "normal"} type='button' role='radio' aria-checked={falla === f.valor}
                            className={`segmentado__opcion ${falla === f.valor ? "segmentado__opcion--activa" : ""}`}
                            onClick={() => setFalla(f.valor)}>
                      {f.texto}
                    </button>
                  ))}
                </div>
                <span className='campo-mandato__ayuda'>{fallaElegida.ayuda}</span>
              </div>
              <div className='acciones'>
                <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void aplicarFalla()}>
                  {ocupado === "falla" ? "Aplicando…" : "Aplicar"}
                </button>
              </div>
            </section>
          )}

          {/* ── Empezar de cero ── */}
          <section className='panel bloque-mandato demo__bloque--peligro' aria-labelledby='demo-reiniciar'>
            <h2 id='demo-reiniciar' className='bloque-mandato__titulo'>Empezar de cero</h2>
            <p className='bloque-mandato__bajada'>
              Borra operaciones, ingresos y la bitácora, y vuelve a las reglas por defecto.
              {simulado ? " También vuelve a los saldos de la semilla." : " Los saldos de belo real no se tocan."}
            </p>
            <div className='gasto__pie demo__pie-peligro'>
              {confirmarReinicio ? (
                <>
                  <span className='campo-mandato__ayuda'>¿Borrar todo y empezar la demo de nuevo?</span>
                  <button type='button' className='boton boton--peligro boton--chico' disabled={ocupado !== null} onClick={() => void reiniciar()}>
                    {ocupado === "reiniciar" ? "Reiniciando…" : "Sí, borrar todo"}
                  </button>
                  <button type='button' className='boton boton--fantasma boton--chico' onClick={() => setConfirmarReinicio(false)}>Cancelar</button>
                </>
              ) : (
                <button type='button' className='boton boton--contorno' onClick={() => setConfirmarReinicio(true)}>Reiniciar demo</button>
              )}
            </div>
          </section>
        </div>

        {/* ── La demo, en palabras (como "Tus reglas, en palabras") ── */}
        <aside className='mandato__lateral'>
          <section className='en-palabras' aria-labelledby='titulo-demo-palabras'>
            <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
              <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
            </svg>
            <h2 id='titulo-demo-palabras' className='en-palabras__titulo'>La demo, en palabras</h2>
            <ul className='en-palabras__lista'>
              <li>{estadoConexion}.</li>
              {simulado ? (
                <>
                  <li>Simular un cobro es un cliente que te paga: BIA lo reparte según tus reglas.</li>
                  <li>Confirmar y mover a la alcancía es lo que harías tú en la app de belo.</li>
                  <li>Con una falla de belo ves que nada se paga dos veces y que lo dudoso se verifica.</li>
                </>
              ) : (
                <>
                  <li>Los cobros son depósitos reales en tu cuenta de belo; el agente los busca solo.</li>
                  <li>Confirmar y mover a la alcancía lo haces tú en la app de belo.</li>
                </>
              )}
              <li>Empezar de cero deja la demo como nueva.</li>
            </ul>
            <p className='en-palabras__nota'>
              {simulado ? "Es el simulador: no se mueve dinero real." : "Con belo real, desde aquí solo se le avisa al agente."}
            </p>
          </section>
        </aside>
      </div>
    </div>
  );
};

export default DemoPage;
