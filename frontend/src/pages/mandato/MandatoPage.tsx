import { useState } from "react";
import { useConsulta } from "../../hooks/useConsulta";
import type { GastoFijo, MontoConMoneda, Reglas } from "../../interfaces/reglas/reglas.interface";
import { reglasService } from "../../services/reglas.service";
import { formatearMonto, formatearPorcentaje } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";

const MONEDAS_LOCALES = ["ARS", "BRL", "COP", "PEN", "MXN", "CLP", "BOB"];
const MONEDAS = ["USD", ...MONEDAS_LOCALES];

/** El mandato en palabras, como lo leería Valentina. */
function enPalabras(r: Reglas): string[] {
  const p = r.pagos;
  const colchon = r.seguridad.saldo_minimo[0];
  return [
    `Aparta el ${formatearPorcentaje(r.ingresos.porcentaje_impuestos)} de cada cobro para impuestos.`,
    `Ahorra entre el ${formatearPorcentaje(r.ingresos.ahorro_minimo)} y el ${formatearPorcentaje(r.ingresos.ahorro_maximo)}, según cómo venga el mes.`,
    `Los pagos de más de ${formatearMonto(p.limite_sin_aprobacion.monto, p.limite_sin_aprobacion.moneda)} me los preguntas.`,
    `No gastes más de ${formatearMonto(p.presupuesto_mensual.monto, p.presupuesto_mensual.moneda)} al mes.`,
    ...(colchon ? [`Nunca me dejes con menos de ${formatearMonto(colchon.monto, colchon.moneda)}.`] : []),
    `Los pagos automáticos no pasan de ${formatearMonto(r.seguridad.tope_diario_automatico.monto, r.seguridad.tope_diario_automatico.moneda)} por día.`,
    `Mis gastos fijos: ${p.gastos_fijos.map((g) => g.comercio.replaceAll("_", " ")).join(", ") || "ninguno"}.`,
  ];
}

const CampoMonto = ({ etiqueta, valor, alCambiar, ayuda }: {
  etiqueta: string; valor: MontoConMoneda; alCambiar: (v: MontoConMoneda) => void; ayuda?: string;
}) => (
  <div className='campo'>
    <span>{etiqueta}</span>
    <div className='campo__doble'>
      <input inputMode='decimal' value={valor.monto} aria-label={`${etiqueta}: monto`}
             onChange={(e) => alCambiar({ ...valor, monto: e.target.value })} />
      <select value={valor.moneda} aria-label={`${etiqueta}: moneda`} onChange={(e) => alCambiar({ ...valor, moneda: e.target.value })}>
        {MONEDAS.map((m) => <option key={m}>{m}</option>)}
      </select>
    </div>
    {ayuda && <span className='campo__ayuda'>{ayuda}</span>}
  </div>
);

const MandatoPage = () => {
  const guardadas = useConsulta(reglasService.obtener, undefined, "No se pudo cargar tu mandato.");
  // null = sin cambios: se muestra el mandato guardado. Al editar, se trabaja sobre una copia.
  const [borrador, setBorrador] = useState<Reglas | null>(null);
  const [estado, setEstado] = useState<{ tipo: "ok" | "error"; texto: string } | null>(null);
  const [guardando, setGuardando] = useState(false);

  const actual = borrador ?? guardadas.datos;

  if (!actual) {
    return (
      <div className='pagina'>
        {guardadas.error ? <p className='aviso aviso--error'>{guardadas.error}</p> : <p className='cargando'>Cargando tu mandato…</p>}
      </div>
    );
  }

  const cambiar = (cambio: (r: Reglas) => void) => {
    setBorrador((previo) => {
      const base = previo ?? guardadas.datos;
      if (!base) return previo;
      const copia = structuredClone(base);
      cambio(copia);
      return copia;
    });
    setEstado(null);
  };

  const cambiarGasto = (i: number, campo: keyof GastoFijo, valor: string | number) =>
    cambiar((r) => { r.pagos.gastos_fijos[i] = { ...r.pagos.gastos_fijos[i], [campo]: valor }; });

  const guardar = async () => {
    setGuardando(true);
    try {
      // Todo gasto fijo tiene que ser un comercio permitido.
      const copia = structuredClone(actual);
      const comercios = new Set([...copia.pagos.comercios_permitidos, ...copia.pagos.gastos_fijos.map((g) => g.comercio)]);
      copia.pagos.comercios_permitidos = [...comercios].filter(Boolean);
      await reglasService.guardar(copia);
      await guardadas.recargar();
      setBorrador(null);
      setEstado({ tipo: "ok", texto: "Mandato guardado. El agente ya trabaja con estas reglas." });
    } catch (err) {
      setEstado({ tipo: "error", texto: getErrorMessage(err, "No se pudo guardar el mandato.") });
    } finally {
      setGuardando(false);
    }
  };

  const r = actual;
  const colchon = r.seguridad.saldo_minimo[0] ?? { monto: "0", moneda: "USD" };

  return (
    <div className='pagina'>
      <header className='pagina__encabezado'>
        <h1 className='pagina__titulo'>Tu mandato.</h1>
        <p className='pagina__bajada'>
          Las reglas que el agente no puede cruzar. Lo que se salga de ellas, te lo pregunta.
        </p>
      </header>

      {guardadas.datos && (
        <section className='tarjeta mandato__palabras' aria-labelledby='titulo-palabras'>
          <h2 id='titulo-palabras' className='seccion__titulo'>Tu mandato, en palabras</h2>
          <ul className='mandato__lista'>
            {enPalabras(guardadas.datos).map((frase) => <li key={frase} className='voz voz--chica'>{frase}</li>)}
          </ul>
        </section>
      )}

      <form className='mandato__formulario' onSubmit={(e) => { e.preventDefault(); void guardar(); }}>
        <fieldset className='tarjeta mandato__grupo'>
          <legend className='seccion__titulo'>Cada cobro</legend>
          <div className='mandato__campos'>
            <label className='campo'>
              <span>Impuestos (%)</span>
              <input inputMode='decimal' value={r.ingresos.porcentaje_impuestos}
                     onChange={(e) => cambiar((x) => { x.ingresos.porcentaje_impuestos = e.target.value; })} />
              <span className='campo__ayuda'>Siempre exacto: la IA nunca lo decide.</span>
            </label>
            <label className='campo'>
              <span>Ahorro mínimo (%)</span>
              <input inputMode='decimal' value={r.ingresos.ahorro_minimo}
                     onChange={(e) => cambiar((x) => { x.ingresos.ahorro_minimo = e.target.value; })} />
            </label>
            <label className='campo'>
              <span>Ahorro máximo (%)</span>
              <input inputMode='decimal' value={r.ingresos.ahorro_maximo}
                     onChange={(e) => cambiar((x) => { x.ingresos.ahorro_maximo = e.target.value; })} />
              <span className='campo__ayuda'>Dentro de este rango, el agente elige según el mes.</span>
            </label>
            <label className='campo'>
              <span>Ahorro si la IA no responde (%)</span>
              <input inputMode='decimal' value={r.ingresos.porcentaje_ahorro}
                     onChange={(e) => cambiar((x) => { x.ingresos.porcentaje_ahorro = e.target.value; })} />
            </label>
            <label className='campo'>
              <span>Tu moneda local</span>
              <select value={r.moneda_local} onChange={(e) => cambiar((x) => { x.moneda_local = e.target.value; })}>
                {MONEDAS_LOCALES.map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
          </div>
        </fieldset>

        <fieldset className='tarjeta mandato__grupo'>
          <legend className='seccion__titulo'>Límites</legend>
          <div className='mandato__campos'>
            <CampoMonto etiqueta='Pagos que salen sin preguntarte, hasta' valor={r.pagos.limite_sin_aprobacion}
                        alCambiar={(v) => cambiar((x) => { x.pagos.limite_sin_aprobacion = v; })} />
            <CampoMonto etiqueta='Presupuesto mensual' valor={r.pagos.presupuesto_mensual}
                        alCambiar={(v) => cambiar((x) => { x.pagos.presupuesto_mensual = v; })} />
            <CampoMonto etiqueta='Nunca dejarme con menos de' valor={colchon}
                        alCambiar={(v) => cambiar((x) => { x.seguridad.saldo_minimo = [v, ...x.seguridad.saldo_minimo.slice(1)]; })} />
            <CampoMonto etiqueta='Tope diario de pagos automáticos' valor={r.seguridad.tope_diario_automatico}
                        alCambiar={(v) => cambiar((x) => { x.seguridad.tope_diario_automatico = v; })} />
          </div>
        </fieldset>

        <fieldset className='tarjeta mandato__grupo'>
          <legend className='seccion__titulo'>Gastos fijos</legend>
          <p className='campo__ayuda'>Prioridad 1 es lo primero que se paga si el dinero no alcanza.</p>
          <div className='gastos' role='table' aria-label='Gastos fijos'>
            <div className='gastos__fila gastos__fila--cabecera' role='row'>
              <span role='columnheader'>Comercio</span>
              <span role='columnheader'>Monto</span>
              <span role='columnheader'>Moneda</span>
              <span role='columnheader'>Prioridad</span>
              <span role='columnheader'><span className='sr-only'>Quitar</span></span>
            </div>
            {r.pagos.gastos_fijos.map((g, i) => (
              <div className='gastos__fila' role='row' key={i}>
                <input aria-label='Comercio' value={g.comercio} onChange={(e) => cambiarGasto(i, "comercio", e.target.value)} />
                <input aria-label='Monto' inputMode='decimal' className='cifra' value={g.monto}
                       onChange={(e) => cambiarGasto(i, "monto", e.target.value)} />
                <select aria-label='Moneda' value={g.moneda} onChange={(e) => cambiarGasto(i, "moneda", e.target.value)}>
                  {MONEDAS.map((m) => <option key={m}>{m}</option>)}
                </select>
                <select aria-label='Prioridad' value={g.prioridad} onChange={(e) => cambiarGasto(i, "prioridad", Number(e.target.value))}>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
                <button type='button' className='boton boton--fantasma' aria-label={`Quitar ${g.comercio || "gasto"}`}
                        onClick={() => cambiar((x) => { x.pagos.gastos_fijos.splice(i, 1); })}>Quitar</button>
              </div>
            ))}
          </div>
          <div className='acciones'>
            <button type='button' className='boton boton--contorno'
                    onClick={() => cambiar((x) => { x.pagos.gastos_fijos.push({ comercio: "", monto: "", moneda: x.moneda_local, prioridad: 3 }); })}>
              Agregar gasto fijo
            </button>
          </div>
        </fieldset>

        {estado && <p className={`aviso ${estado.tipo === "ok" ? "aviso--exito" : "aviso--error"}`} role='status'>{estado.texto}</p>}
        <div className='acciones'>
          <button type='submit' className='boton boton--primario' disabled={guardando}>
            {guardando ? "Guardando…" : "Guardar mandato"}
          </button>
          <button type='button' className='boton boton--fantasma' disabled={guardando}
                  onClick={() => { setBorrador(null); setEstado(null); }}>
            Descartar cambios
          </button>
        </div>
      </form>
    </div>
  );
};

export default MandatoPage;
