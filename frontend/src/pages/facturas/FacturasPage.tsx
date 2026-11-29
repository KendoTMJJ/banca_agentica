import { useCallback, useState, type DragEvent } from "react";
import { isAxiosError } from "axios";
import { DiagnosticoOperacion } from "../../components/actividad/MovimientoFila";
import EstadoBadge, { IconoDeEstado } from "../../components/shared/EstadoBadge";
import { useConsulta } from "../../hooks/useConsulta";
import type { VisualDecision } from "../../interfaces/explicacion/explicacion.interface";
import type { AnalisisFactura, FacturaEntrada, TipoImagen } from "../../interfaces/factura/factura.interface";
import type { Reglas } from "../../interfaces/reglas/reglas.interface";
import { explicacionesService } from "../../services/explicaciones.service";
import { facturasService } from "../../services/facturas.service";
import { operacionesService } from "../../services/operaciones.service";
import { reglasService } from "../../services/reglas.service";
import { formatearMontoCorto, formatearPorcentaje } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";
import { nombreGasto } from "../../utils/mandato";

const TIPOS: TipoImagen[] = ["image/png", "image/jpeg", "image/webp", "application/pdf"];
const MAX_BYTES = 8 * 1024 * 1024;
const NO_ES_GASTO_FIJO = "Esa factura no corresponde a un gasto fijo de tus reglas.";

const capital = (texto: string) => texto.charAt(0).toLocaleUpperCase("es") + texto.slice(1);

function leerArchivo(archivo: File): Promise<string> {
  return new Promise((resolver, rechazar) => {
    const lector = new FileReader();
    lector.onload = () => resolver(String(lector.result).replace(/^data:[^,]*,/, ""));
    lector.onerror = () => rechazar(lector.error);
    lector.readAsDataURL(archivo);
  });
}

function cuandoVence(f: AnalisisFactura): string | null {
  if (f.dias_para_vencer == null) return null;
  if (f.dias_para_vencer < 0) return "ya venció";
  if (f.dias_para_vencer === 0) return "vence hoy";
  return f.dias_para_vencer === 1 ? "vence mañana" : `vence en ${f.dias_para_vencer} días`;
}

// ─── Una factura analizada ──────────────────────────────────────────────────────────────────

const TarjetaFactura = ({ f, reglas, alDecidir }: { f: AnalisisFactura; reglas: Reglas | null; alDecidir: () => void }) => {
  const [enviando, setEnviando] = useState<"aprobar" | "rechazar" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const destinoMandato = reglas?.pagos.gastos_fijos.find((g) => g.comercio === f.comercio)?.destino;
  const variacion = f.variacion_pct != null ? Number(f.variacion_pct) : null;
  const pideOk = f.estado_operacion === "requiere_aprobacion" && f.operacion_id;
  // Frenada por el mandato: la regla en palabras sale de la explicación de la operación.
  const frenada = f.estado_operacion === "bloqueada" && f.operacion_id ? f.operacion_id : null;
  const pedirPorQue = useCallback(
    () => (frenada ? explicacionesService.deOperacion(frenada) : Promise.resolve(null)),
    [frenada],
  );
  const explicacionPago = useConsulta(pedirPorQue);
  const porQueFrenada = explicacionPago.datos?.visuales.find((v): v is VisualDecision => v.tipo === "decision")?.por_que;

  const decidir = async (accion: "aprobar" | "rechazar") => {
    if (!f.operacion_id) return;
    setEnviando(accion);
    setError(null);
    try {
      await operacionesService[accion](f.operacion_id, { aprobado_por: "valentina" });
      alDecidir();
    } catch (err) {
      if (isAxiosError(err) && err.response?.status === 409) {
        setError("Este pago ya fue decidido.");
        alDecidir();
      } else setError(getErrorMessage(err, "No se pudo enviar tu decisión. Intenta de nuevo."));
    } finally {
      setEnviando(null);
    }
  };

  const insight = f.ya_pagado ? { clase: "tono--hecho", texto: "Ya estaba pagado" }
    : f.inusual && variacion != null ? { clase: "tono--espera", texto: `Es un ${formatearPorcentaje(Math.abs(variacion))} ${variacion >= 0 ? "más" : "menos"} de lo habitual` }
    : f.inusual ? { clase: "tono--espera", texto: "No es lo habitual" }
    : f.habitual ? { clase: "tono--neutro", texto: "Coincide con lo habitual" }
    : null;

  return (
    <article className='panel factura' aria-label={`Factura de ${nombreGasto(f.comercio)}`}>
      <div className='factura__principal'>
        <div className='factura__meta'>
          <svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
               strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
            <path d='M7 3h7l4 4v14H7z' /><path d='M14 3v4h4M10 12h5M10 16h5' />
          </svg>
          {/* TODO: el análisis no guarda el nombre del archivo subido; se muestra cómo se leyó. */}
          {[f.fuente_lectura === "llm" ? "Leída por la IA" : "Cargada a mano", cuandoVence(f)].filter(Boolean).join(" · ")}
        </div>
        <h2 className='factura__comercio'>{capital(nombreGasto(f.comercio))}</h2>
        <p className='factura__monto cifra'>{formatearMontoCorto(f.monto, f.moneda)}</p>
        {f.ya_pagado ? (
          <span className='estado estado--hecho'><IconoDeEstado icono='check' />No hago nada</span>
        ) : pideOk ? (
          <span className='estado estado--espera'><IconoDeEstado icono='pausa' />Te lo pregunto antes de pagar</span>
        ) : f.estado_operacion ? (
          <EstadoBadge estado={f.estado_operacion} />
        ) : (
          <span className='estado estado--neutro'><IconoDeEstado icono='menos' />Sin pago propuesto</span>
        )}
      </div>
      <div className='factura__detalle'>
        {insight && <strong className={`factura__insight ${insight.clase}`}>{insight.texto}</strong>}
        <p className='factura__explicacion'>{f.explicacion}</p>
        {frenada && (
          <p className='factura__aviso factura__aviso--alerta'>
            No la pago: {porQueFrenada ? porQueFrenada.charAt(0).toLocaleLowerCase("es") + porQueFrenada.slice(1) : "se sale de tus reglas."}
          </p>
        )}
        {f.operacion_id && (f.estado_operacion === "fallida" || f.estado_operacion === "desconocida") && (
          <DiagnosticoOperacion opId={f.operacion_id} />
        )}
        {f.destino_distinto && (
          <p className='factura__aviso'>
            La factura trae otra dirección para pagar. Uso la de tu mandato{destinoMandato?.direccion ? `: ${destinoMandato.direccion}` : ""}.
          </p>
        )}
        {error && <p className='aviso aviso--error' role='alert'>{error}</p>}
        {pideOk && (
          <div className='acciones'>
            <button type='button' className='boton boton--primario boton--chico' disabled={enviando !== null} onClick={() => void decidir("aprobar")}>
              {enviando === "aprobar" ? "Aprobando…" : "Aprobar pago"}
            </button>
            <button type='button' className='boton boton--contorno boton--chico' disabled={enviando !== null} onClick={() => void decidir("rechazar")}>
              {enviando === "rechazar" ? "Rechazando…" : "Rechazar"}
            </button>
          </div>
        )}
      </div>
    </article>
  );
};

// ─── Página ─────────────────────────────────────────────────────────────────────────────────

const FacturasPage = () => {
  const historial = useConsulta(() => facturasService.listar(30), 15000, "No se pudieron cargar tus facturas.");
  const reglas = useConsulta(reglasService.obtener);
  const gastos = reglas.datos?.pagos.gastos_fijos.filter((g) => g.comercio.trim()) ?? [];

  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nueva, setNueva] = useState<AnalisisFactura | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const [mano, setMano] = useState({ comercio: "", monto: "", moneda: "", vencimiento: "" });

  const enviar = async (factura: FacturaEntrada) => {
    setEnviando(true);
    setError(null);
    try {
      setNueva(await facturasService.subir(factura));
      void historial.recargar();
    } catch (err) {
      setError(isAxiosError(err) && err.response?.status === 422
        ? `${NO_ES_GASTO_FIJO} ${getErrorMessage(err, "")}`.trim()
        : getErrorMessage(err, "No pude leer la factura. Intenta de nuevo."));
    } finally {
      setEnviando(false);
    }
  };

  const subirArchivo = async (archivo: File | undefined) => {
    if (!archivo) return;
    if (!TIPOS.includes(archivo.type as TipoImagen)) return setError("Sube una foto (PNG, JPG o WebP) o un PDF.");
    if (archivo.size > MAX_BYTES) return setError("El archivo es muy grande: sube uno de hasta 8 MB.");
    await enviar({ imagen_base64: await leerArchivo(archivo), tipo_imagen: archivo.type as TipoImagen });
  };

  const soltar = (e: DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setArrastrando(false);
    void subirArchivo(e.dataTransfer.files[0]);
  };

  const comercio = mano.comercio || gastos[0]?.comercio || "";
  const moneda = mano.moneda || gastos.find((g) => g.comercio === comercio)?.moneda || reglas.datos?.moneda_local || "USD";
  const enviarAMano = () => {
    if (!comercio || !mano.monto.trim()) return setError("Elige el gasto fijo y escribe el monto.");
    void enviar({ comercio, monto: mano.monto.trim().replace(",", "."), moneda, ...(mano.vencimiento ? { vencimiento: mano.vencimiento } : {}) });
  };

  const anteriores = (historial.datos ?? []).filter((f) => f.id !== nueva?.id);

  return (
    <div className='pagina facturas'>
      <header className='encabezado'>
        <h1 className='encabezado__titulo'>Tus facturas</h1>
        <p className='encabezado__bajada'>
          Sube la factura de un gasto fijo. El agente la lee, la compara con lo que sueles pagar y prepara el pago con tus reglas.
        </p>
      </header>

      <section className='subir-factura' aria-labelledby='titulo-subir'>
        <span className='chip-ia'>
          <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
               strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
            <path d='M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z' />
          </svg>
          Lee la IA. Decide el motor, sin IA
        </span>
        <h2 id='titulo-subir' className='sr-only'>Subir una factura</h2>
        <label className={`zona-archivo ${arrastrando ? "zona-archivo--activa" : ""}`}
               onDragOver={(e) => { e.preventDefault(); setArrastrando(true); }} onDragLeave={() => setArrastrando(false)} onDrop={soltar}>
          <input type='file' className='zona-archivo__input' accept={TIPOS.join(",")} disabled={enviando}
                 onChange={(e) => { void subirArchivo(e.target.files?.[0]); e.target.value = ""; }} />
          <span className='zona-archivo__icono'>
            <svg width='30' height='30' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2'
                 strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
              <path d='M12 16V4M7 9l5-5 5 5M5 20h14' />
            </svg>
          </span>
          <span className='zona-archivo__texto'>
            {enviando ? "Leyendo tu factura…" : <>Arrastra la foto o el PDF de tu factura, o <span className='zona-archivo__enlace'>elige un archivo</span></>}
          </span>
        </label>

        <details className='factura-a-mano'>
          <summary>O escríbela a mano</summary>
          <form className='factura-a-mano__campos' onSubmit={(e) => { e.preventDefault(); enviarAMano(); }}>
            <label className='factura-a-mano__campo factura-a-mano__campo--gasto'>Gasto fijo
              <select className='campo-pildora' value={comercio} onChange={(e) => setMano({ ...mano, comercio: e.target.value, moneda: "" })}>
                {gastos.length === 0 && <option value=''>No tienes gastos fijos en tus reglas</option>}
                {gastos.map((g) => <option key={g.comercio} value={g.comercio}>{capital(nombreGasto(g.comercio))}</option>)}
              </select>
            </label>
            <label className='factura-a-mano__campo'>Monto
              <input className='campo-pildora cifra' inputMode='decimal' value={mano.monto} onChange={(e) => setMano({ ...mano, monto: e.target.value })} />
            </label>
            <label className='factura-a-mano__campo factura-a-mano__campo--moneda'>Moneda
              <select className='campo-pildora' value={moneda} onChange={(e) => setMano({ ...mano, moneda: e.target.value })}>
                {[...new Set(["USD", reglas.datos?.moneda_local ?? "ARS", moneda])].map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
            <label className='factura-a-mano__campo'>Vence
              <input type='date' className='campo-pildora' value={mano.vencimiento} onChange={(e) => setMano({ ...mano, vencimiento: e.target.value })} />
            </label>
            <button type='submit' className='boton boton--primario factura-a-mano__enviar' disabled={enviando || gastos.length === 0}>
              {enviando ? "Analizando…" : "Analizar factura"}
            </button>
          </form>
        </details>
        <p className='subir-factura__nota'>Solo pago a la dirección que está en tus reglas, nunca a la que traiga la factura.</p>
      </section>

      <div className='facturas__lista' aria-live='polite'>
        {error && <p className='aviso aviso--error' role='alert'>{error}</p>}
        {nueva && <TarjetaFactura f={nueva} reglas={reglas.datos} alDecidir={() => { setNueva(null); void historial.recargar(); }} />}
        {historial.error && <p className='aviso aviso--error'>{historial.error}</p>}
        {historial.datos && anteriores.length === 0 && !nueva && (
          <p className='facturas__vacio'>Todavía no subiste facturas. Cuando subas una, aparece acá con lo que encontró el agente.</p>
        )}
        {anteriores.map((f) => <TarjetaFactura key={f.id ?? `${f.comercio}-${f.fecha}`} f={f} reglas={reglas.datos} alDecidir={() => void historial.recargar()} />)}
      </div>
    </div>
  );
};

export default FacturasPage;
