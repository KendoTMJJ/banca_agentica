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
import { formatearMonto } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";

type Mensaje = { tipo: "ok" | "error"; texto: string } | null;

const DemoPage = () => {
  const salud = useConsulta(cuentaService.salud, 15000, "El backend no responde.");
  const enBelo = useConsulta(async () => (await operacionesService.listar(undefined, 300))
    .filter((o) => o.estado === "esperando_confirmacion" || o.estado === "esperando_persona"), 4000);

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

  const aprobarEnBelo = (op: Operacion, aprobar: boolean) => accion(op.id, async () => {
    const id = op.resultado?.id_transaccion;
    if (typeof id !== "string") throw new Error("La operación no tiene una transacción de Belo.");
    await demoService.aprobarEnBelo(id, aprobar);
    return aprobar ? "Confirmado en Belo. El agente sigue solo." : "Rechazado en Belo: no se movió dinero.";
  });

  const moverAAlcancia = (op: Operacion) => accion(op.id, async () => {
    const alcancia = op.resultado?.alcancia_id;
    if (typeof alcancia !== "string") throw new Error("La operación no indica a qué alcancía mover.");
    await demoService.moverAAlcancia(alcancia.replace(/^alcancia:/, ""), op.monto);
    return "Movido a la alcancía. El agente lo verificará en el próximo chequeo.";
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

  return (
    <div className='pagina'>
      <header className='pagina__encabezado'>
        <h1 className='pagina__titulo'>Zona de demo.</h1>
        <p className='pagina__bajada'>
          Lo que en la realidad haría una persona: un cliente que paga, Valentina que confirma en Belo o que mueve plata a su alcancía.
        </p>
        <span className={`en-vivo ${salud.datos?.grafo_conectado ? "en-vivo--activo" : "en-vivo--respaldo"}`}>
          {salud.error ? "El backend no responde"
            : salud.datos?.grafo_conectado ? "Agentes conectados" : "Agentes sin conectar: el flujo es provisional"}
        </span>
      </header>

      {mensaje && <p className={`aviso ${mensaje.tipo === "ok" ? "aviso--exito" : "aviso--error"}`} role='status'>{mensaje.texto}</p>}

      <div className='demo'>
        <section className='tarjeta demo__bloque' aria-labelledby='demo-cobro'>
          <h2 id='demo-cobro' className='demo__titulo'>Llega un cobro</h2>
          <p className='campo__ayuda'>Un cliente paga en dólares. Con Belo real, el cobro es un depósito de verdad.</p>
          <label className='campo'>
            <span>Cliente</span>
            <input value={cliente} onChange={(e) => setCliente(e.target.value)} maxLength={100} />
          </label>
          <label className='campo'>
            <span>Monto (USD)</span>
            <input inputMode='decimal' className='cifra' value={monto} onChange={(e) => setMonto(e.target.value)} />
          </label>
          <div className='acciones'>
            <button type='button' className='boton boton--primario' disabled={ocupado !== null || !cliente || !monto} onClick={() => void llegaCobro()}>
              {ocupado === "cobro" ? "Enviando…" : "Simular cobro"}
            </button>
            <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void revisar()}>
              {ocupado === "revisar" ? "Buscando…" : "Buscar depósitos en Belo"}
            </button>
          </div>
          <Link to='/actividad' className='boton boton--fantasma demo__enlace'>Ver cómo lo repartió →</Link>
        </section>

        <section className='tarjeta demo__bloque' aria-labelledby='demo-belo'>
          <h2 id='demo-belo' className='demo__titulo'>Lo que Valentina hace en Belo</h2>
          {enBelo.datos && enBelo.datos.length === 0 && (
            <p className='campo__ayuda'>Nada espera confirmación en Belo ni un movimiento a la alcancía.</p>
          )}
          <ul className='demo__lista'>
            {(enBelo.datos ?? []).map((op) => (
              <li key={op.id} className='demo__item'>
                <span>{TIPOS[op.tipo]} · <span className='cifra'>{formatearMonto(op.monto, op.moneda)}</span></span>
                <div className='acciones'>
                  {op.estado === "esperando_persona" ? (
                    <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void moverAAlcancia(op)}>
                      Mover a la alcancía
                    </button>
                  ) : (
                    <>
                      <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void aprobarEnBelo(op, true)}>
                        Confirmar
                      </button>
                      <button type='button' className='boton boton--fantasma' disabled={ocupado !== null} onClick={() => void aprobarEnBelo(op, false)}>
                        Rechazar
                      </button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section className='tarjeta demo__bloque' aria-labelledby='demo-falla'>
          <h2 id='demo-falla' className='demo__titulo'>Belo falla</h2>
          <p className='campo__ayuda'>Para mostrar que nada se paga dos veces y que lo dudoso se verifica.</p>
          <label className='campo'>
            <span>La próxima operación</span>
            <select value={falla} onChange={(e) => setFalla(e.target.value as typeof falla)}>
              <option value=''>Funciona normal</option>
              <option value='caida_antes'>Belo no responde (no procesa)</option>
              <option value='timeout_despues'>Belo procesa pero no responde</option>
            </select>
          </label>
          <div className='acciones'>
            <button type='button' className='boton boton--contorno' disabled={ocupado !== null} onClick={() => void aplicarFalla()}>Aplicar</button>
          </div>
        </section>

        <section className='tarjeta demo__bloque demo__bloque--peligro' aria-labelledby='demo-reiniciar'>
          <h2 id='demo-reiniciar' className='demo__titulo'>Empezar de cero</h2>
          <p className='campo__ayuda'>Borra operaciones, ingresos y la bitácora, y vuelve al mandato por defecto. Con Belo real, los saldos no se tocan.</p>
          <div className='acciones'>
            {confirmarReinicio ? (
              <>
                <button type='button' className='boton boton--contorno boton--peligro' disabled={ocupado !== null} onClick={() => void reiniciar()}>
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
