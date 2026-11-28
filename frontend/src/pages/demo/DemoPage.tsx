import { useState } from "react";
import { Link } from "react-router-dom";
import { isAxiosError } from "axios";
import { TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { ModoFalla } from "../../interfaces/demo/demo.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import { cuentaService } from "../../services/cuenta.service";
import { demoService } from "../../services/demo.service";
import { operacionesService } from "../../services/operaciones.service";
import { formatearHora, formatearMonto } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";

type Mensaje = { tipo: "ok" | "error"; texto: string } | null;

/** Solo se abre un link de Belo si es https: viene de la API, pero se valida igual. */
function linkSeguro(valor: unknown): string | null {
  return typeof valor === "string" && valor.startsWith("https://") ? valor : null;
}

function instruccionDe(op: Operacion): { texto?: unknown; alcancia_id?: unknown; monto?: unknown } {
  return (op.resultado?.instruccion ?? {}) as { texto?: unknown; alcancia_id?: unknown; monto?: unknown };
}

const DemoPage = () => {
  const salud = useConsulta(cuentaService.salud, 15000, "El backend no responde.");
  const enBelo = useConsulta(async () => (await operacionesService.listar(undefined, 300))
    .filter((o) => o.estado === "esperando_confirmacion" || o.estado === "esperando_persona"), 4000);
  const simulado = salud.datos?.belo_modo === "simulado";

  const [cliente, setCliente] = useState("Estudio Norte");
  const [monto, setMonto] = useState("1000.00");
  const [falla, setFalla] = useState<"" | "caida_antes" | "timeout_despues">("");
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
          {salud.error ? "El backend no responde"
            : !salud.datos ? "Conectando…"
            : !salud.datos.grafo_conectado ? "Agentes sin conectar: el flujo es provisional"
              : simulado ? "Agentes conectados · Simulador de belo" : "Agentes conectados · belo real"}
        </span>
      </div>

      {mensaje && <p className={`aviso ${mensaje.tipo === "ok" ? "aviso--exito" : "aviso--error"}`} role='status'>{mensaje.texto}</p>}

      <div className='demo'>
        <section className='panel demo__bloque' aria-labelledby='demo-cobro'>
          <h2 id='demo-cobro' className='demo__titulo'>Llega un cobro</h2>
          {simulado ? (
            <>
              <p className='demo__ayuda'>Un cliente paga en dólares. En el simulador, el cobro se dispara desde aquí.</p>
              <div className='demo__campos'>
                <label className='campo-mandato demo__campo'>
                  <span className='campo-mandato__etiqueta'>Cliente</span>
                  <input className='campo-pildora' value={cliente} onChange={(e) => setCliente(e.target.value)} maxLength={100} />
                </label>
                <label className='campo-mandato demo__campo'>
                  <span className='campo-mandato__etiqueta'>Monto (USD)</span>
                  <input className='campo-pildora cifra' inputMode='decimal' value={monto} onChange={(e) => setMonto(e.target.value)} />
                </label>
              </div>
            </>
          ) : (
            <p className='demo__ayuda'>
              Un cliente (o alguien del equipo) deposita USDT en la cuenta de Belo. El agente lo encuentra solo cada pocos
              segundos, o al tocar «Buscar depósitos en belo».
            </p>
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
          </div>
          <Link to='/actividad' className='boton boton--fantasma demo__enlace'>Ver cómo lo repartió →</Link>
        </section>

        <section className='panel demo__bloque' aria-labelledby='demo-belo'>
          <h2 id='demo-belo' className='demo__titulo'>Lo que Valentina hace en belo</h2>
          {enBelo.datos && enBelo.datos.length === 0 && (
            <p className='demo__ayuda'>Nada espera confirmación en belo ni un movimiento a la alcancía.</p>
          )}
          <ul className='demo__lista'>
            {(enBelo.datos ?? []).map((op) => (
              <li key={op.id} className='demo__item'>
                <span>{TIPOS[op.tipo]} · <span className='cifra'>{formatearMonto(op.monto, op.moneda)}</span></span>
                <div className='acciones'>{pasoEnBelo(op)}</div>
              </li>
            ))}
          </ul>
          {!simulado && (
            <div className='acciones'>
              <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void verificar()}>
                {ocupado === "verificar" ? "Revisando…" : "Ya lo hice: revisar en belo"}
              </button>
              <span className='demo__ayuda'>El agente también lo revisa solo cada pocos segundos.</span>
            </div>
          )}
        </section>

        {simulado && (
          <section className='panel demo__bloque' aria-labelledby='demo-falla'>
            <h2 id='demo-falla' className='demo__titulo'>belo falla</h2>
            <p className='demo__ayuda'>Para mostrar que nada se paga dos veces y que lo dudoso se verifica.</p>
            <label className='campo-mandato'>
              <span className='campo-mandato__etiqueta'>La próxima operación</span>
              <select className='campo-pildora' value={falla} onChange={(e) => setFalla(e.target.value as typeof falla)}>
                <option value=''>Funciona normal</option>
                <option value='caida_antes'>Belo no responde (no procesa)</option>
                <option value='timeout_despues'>Belo procesa pero no responde</option>
              </select>
            </label>
            <div className='acciones'>
              <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void aplicarFalla()}>Aplicar</button>
            </div>
          </section>
        )}

        <section className='panel demo__bloque demo__bloque--peligro' aria-labelledby='demo-reiniciar'>
          <h2 id='demo-reiniciar' className='demo__titulo'>Empezar de cero</h2>
          <p className='demo__ayuda'>
            Borra operaciones, ingresos y la bitácora, y vuelve al mandato por defecto.
            {simulado ? " También vuelve a los saldos de la semilla." : " Los saldos de Belo real no se tocan."}
          </p>
          <div className='acciones'>
            {confirmarReinicio ? (
              <>
                <button type='button' className='boton boton--peligro' disabled={ocupado !== null} onClick={() => void reiniciar()}>
                  {ocupado === "reiniciar" ? "Reiniciando…" : "Sí, borrar todo"}
                </button>
                <button type='button' className='boton boton--fantasma' onClick={() => setConfirmarReinicio(false)}>Cancelar</button>
              </>
            ) : (
              <button type='button' className='boton boton--contorno' onClick={() => setConfirmarReinicio(true)}>Reiniciar demo</button>
            )}
          </div>
        </section>
      </div>
    </div>
  );
};

export default DemoPage;
