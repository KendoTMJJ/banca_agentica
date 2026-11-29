import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { BloqueBolsillos } from "../../components/mandato/Bolsillos";
import { BloqueCobro, BloqueGastos, BloqueLimites, PanelEnPalabras } from "../../components/mandato/BloquesMandato";
import SimulacionMandato from "../../components/mandato/SimulacionMandato";
import { ElegirMoneda } from "../../components/mandato/TarjetasMandato";
import Bandera from "../../components/shared/Bandera";
import Cosmos from "../../components/cosmos/Cosmos";
import Marca from "../../components/shared/Marca";
import { useConsulta } from "../../hooks/useConsulta";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import type { Reglas } from "../../interfaces/reglas/reglas.interface";
import { cuentaService } from "../../services/cuenta.service";
import { inteligenciaService } from "../../services/inteligencia.service";
import { reglasService } from "../../services/reglas.service";
import { describirCuenta } from "../../constants/estados";
import { formatearMonto } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";
import { prepararMandato, problemaBolsillos } from "../../utils/mandato";
import { marcarOnboardingCompleto } from "../../utils/onboarding";

const PASOS = ["Conecta belo", "Cada cobro", "Tus límites", "Tus gastos fijos", "Prueba tus reglas"];

const TITULOS: { titulo: string; bajada: string }[] = [
  { titulo: "Hola, soy tu agente. Ya veo tu cuenta de belo", bajada: "Trabajo con tus saldos reales. En los próximos pasos me dices qué puedo hacer con ellos." },
  { titulo: "¿Qué hago cada vez que te pagan?", bajada: "Primero aparto tus impuestos. Con lo que sobre después de tus gastos fijos, te propongo cuánto poner en cada uno de tus bolsillos." },
  { titulo: "¿Hasta dónde puedo llegar sin preguntarte?", bajada: "Todo lo que pase estos límites te lo pregunto antes. Si no sabes qué poner, deja los que sugiero." },
  { titulo: "¿Qué pagas cada mes?", bajada: "Con esto sé cuánto pasar a pesos y qué pagar primero." },
  { titulo: "Antes de activarlo, probémoslo", bajada: "Lo pruebo con lo que pasó en tus últimos meses y con tres meses difíciles." },
];

const Icono = ({ ok }: { ok: boolean }) => (
  <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='3'
       strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    {ok ? <path d='M5 12l5 5 9-10' /> : <path d='M6 6l12 12M18 6L6 18' />}
  </svg>
);

const Flecha = () => (
  <svg className='boton__flecha' width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.4'
       strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    <path d='M5 12h14M13 6l6 6-6 6' />
  </svg>
);

// ─── Paso 1: Conecta belo ────────────────────────────────────────────────────────────────────

/** Lo que vale 1 USD en la moneda elegida (lo que paga belo al vender USDT). Se monta de nuevo por moneda. */
const TasaDolar = ({ moneda }: { moneda: string }) => {
  const cotizaciones = useConsulta(() => cuentaService.cotizaciones(moneda));
  const usdt = cotizaciones.datos?.cotizaciones.find((c) => c.activo === "USDT");
  if (!usdt?.vendes) return <span className='conexion-belo__tasa conexion-belo__tasa--cargando' aria-hidden='true' />;
  return (
    <span className='conexion-belo__tasa cifra' role='status'>
      1 USD = {formatearMonto(usdt.vendes, moneda)}
      {cotizaciones.datos?.fuente !== "api" && <span className='conexion-belo__tasa-nota'> · de respaldo</span>}
    </span>
  );
};

const PasoConectar = ({ alcancias, monedaLocal, alElegirMoneda }: {
  alcancias: Alcancia[] | null; monedaLocal: string; alElegirMoneda: (m: string) => void;
}) => {
  const salud = useConsulta(cuentaService.salud);
  const saldos = useConsulta(cuentaService.saldos, undefined, "No pude leer tu cuenta de belo.");
  const conectada = Boolean(saldos.datos) && !saldos.error;
  const saldo = (moneda: string) => saldos.datos?.find((s) => s.moneda === moneda && !describirCuenta(s.cuenta, s.moneda).apartada);
  const usd = saldo("USD");
  const local = saldo(monedaLocal);

  return (
    <div className='bienvenida__columna'>
      <section className='panel conexion-belo' aria-live='polite'>
        <div className='conexion-belo__cabecera'>
          <span className={`conexion-belo__estado ${conectada ? "conexion-belo__estado--ok" : ""}`}>
            {conectada ? "Tu cuenta de belo está conectada" : saldos.error ? "Todavía no pude conectarme con belo" : "Conectando con belo…"}
          </span>
          {salud.datos?.belo_modo && (
            <span className='conexion-belo__modo'>{salud.datos.belo_modo === "mcp" ? "belo real" : "Simulador de belo"}</span>
          )}
        </div>
        {saldos.error && <p className='tarea__texto'>{saldos.error} Puedes seguir igual y armar tus reglas.</p>}
        {conectada && (
          <div className='conexion-belo__moneda'>
            <div className='conexion-belo__moneda-fila'>
              <span className='campo-mandato__etiqueta'>¿En qué moneda vives?</span>
              <TasaDolar key={monedaLocal} moneda={monedaLocal} />
            </div>
            <ElegirMoneda etiqueta='Tu moneda local' valor={monedaLocal} alCambiar={alElegirMoneda} />
          </div>
        )}
        {conectada && (
          <div className='conexion-belo__datos'>
            <div className='conexion-belo__dato'><span className='conexion-belo__etiqueta'><Bandera moneda='USD' tamano={18} />Dólares</span><strong className='cifra'>{usd ? formatearMonto(usd.disponible, usd.moneda) : "—"}</strong></div>
            <div className='conexion-belo__dato'>
              <span key={`n-${monedaLocal}`} className='conexion-belo__cambia conexion-belo__etiqueta'>
                <Bandera moneda={monedaLocal} tamano={18} />
                {describirCuenta(`cuenta_${monedaLocal.toLowerCase()}`, monedaLocal).nombre}</span>
              <strong key={`v-${monedaLocal}`} className='cifra conexion-belo__cambia'>
                {local ? formatearMonto(local.disponible, local.moneda) : formatearMonto(0, monedaLocal)}
              </strong>
            </div>
            <div className='conexion-belo__dato'>
              <span>Alcancías</span>
              <strong>{alcancias ? `${alcancias.length} ${alcancias.length === 1 ? "encontrada" : "encontradas"}` : "—"}</strong>
            </div>
          </div>
        )}
      </section>
      <div className='bienvenida__listas'>
        <section className='panel lista-garantias'>
          <strong className='lista-garantias__titulo'>Lo que leo</strong>
          <ul className='lista-garantias__lista'>
            {["Tus saldos y tus alcancías", "Tus movimientos, para saber quién te paga y qué ya pagaste", "La cotización del dólar en belo"]
              .map((t) => <li key={t}><span className='tono--hecho'><Icono ok /></span>{t}</li>)}
          </ul>
        </section>
        <section className='panel lista-garantias'>
          <strong className='lista-garantias__titulo'>Lo que nunca hago sin ti</strong>
          <ul className='lista-garantias__lista'>
            {["Mover plata fuera de tus reglas", "Pagar a una dirección que no esté en tus reglas", "Confirmar en belo por ti: eso siempre lo haces tú"]
              .map((t) => <li key={t}><span className='tono--alerta'><Icono ok={false} /></span>{t}</li>)}
          </ul>
        </section>
      </div>
    </div>
  );
};

// ─── Paso 5: Prueba tu mandato ───────────────────────────────────────────────────────────────

const PasoPrueba = ({ borrador }: { borrador: Reglas }) => {
  const simulacion = useConsulta(() => inteligenciaService.simularMandato(prepararMandato(borrador)), undefined,
    "No pude probar tus reglas. Intenta de nuevo en un momento.");
  const [probando, setProbando] = useState(false);
  const probar = async () => {
    setProbando(true);
    await simulacion.recargar();
    setProbando(false);
  };
  return (
    <SimulacionMandato simulacion={simulacion.datos} error={simulacion.error} probando={probando}
                       desactualizada={false} alProbar={() => void probar()} />
  );
};

// ─── El asistente ────────────────────────────────────────────────────────────────────────────

const Asistente = ({ guardadas, alcancias, errorAlcancias, monedaSugerida }: {
  guardadas: Reglas; alcancias: Alcancia[] | null; errorAlcancias: string | null; monedaSugerida: string | null;
}) => {
  const navegar = useNavigate();
  const { paso: pasoUrl } = useParams();
  const paso = Math.min(Math.max(Number(pasoUrl) || 1, 1), PASOS.length);
  // El borrador vive aquí mientras se recorren los pasos; solo se guarda al final.
  const [borrador, setBorrador] = useState<Reglas>(() => {
    const copia = structuredClone(guardadas);
    if (monedaSugerida) copia.moneda_local = monedaSugerida;
    return copia;
  });
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const cambiar = (cambio: (r: Reglas) => void) => setBorrador((previo) => {
    const copia = structuredClone(previo);
    cambio(copia);
    return copia;
  });

  const activar = async () => {
    setGuardando(true);
    setError(null);
    try {
      await reglasService.guardar(prepararMandato(borrador));
      marcarOnboardingCompleto();
      navegar("/");
    } catch (err) {
      setError(getErrorMessage(err, "No se pudieron guardar tus reglas. Intenta de nuevo."));
      setGuardando(false);
    }
  };

  const { titulo, bajada } = TITULOS[paso - 1];
  const conPalabras = paso === 2 || paso === 3;

  return (
    <div className='bienvenida'>
      <Cosmos />
      <header className='bienvenida__barra'>
        <span className='navbar__marca'><Marca /><span className='navbar__nombre'>Banca agéntica</span></span>
        <span className='bienvenida__paso'>Paso {paso} de {PASOS.length}</span>
        <Link to='/' className='bienvenida__despues'>Terminar después</Link>
      </header>

      <div className='bienvenida__cuerpo'>
        <aside className='riel' aria-label='Pasos'>
          <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
            <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
          </svg>
          <p className='riel__titulo'>Armemos las reglas de BIA</p>
          <ol className='riel__pasos'>
            {PASOS.map((nombre, i) => (
              <li key={nombre} aria-current={i + 1 === paso ? "step" : undefined}
                  className={`riel__paso ${i + 1 === paso ? "riel__paso--actual" : i + 1 < paso ? "riel__paso--hecho" : ""}`}>
                <span className='riel__numero'>{i + 1 < paso ? <Icono ok /> : i + 1}</span>
                {nombre}{i + 1 < paso && <span className='sr-only'> (hecho)</span>}
              </li>
            ))}
          </ol>
          <div className='riel__progreso' role='progressbar' aria-label='Avance del asistente'
               aria-valuemin={1} aria-valuemax={PASOS.length} aria-valuenow={paso}>
            <svg viewBox='0 0 100 4' preserveAspectRatio='none' aria-hidden='true'>
              <rect className='riel__progreso-fondo' width='100' height='4' rx='2' />
              <rect className='riel__progreso-barra' width={(paso / PASOS.length) * 100} height='4' rx='2' />
            </svg>
          </div>
          <p className='riel__nota'>Puedes cambiar todo después, en Reglas de BIA.</p>
        </aside>

        <main className='bienvenida__contenido'>
          <header key={`titulo-${paso}`} className='bienvenida__encabezado bienvenida__aparece'>
            <h1 className='bienvenida__titulo'>{titulo}</h1>
            <p className='encabezado__bajada'>{bajada}</p>
          </header>

          <div key={`paso-${paso}`} className='bienvenida__fila bienvenida__aparece bienvenida__aparece--despues'>
            <div className='bienvenida__principal'>
              {paso === 1 && <PasoConectar alcancias={alcancias} monedaLocal={borrador.moneda_local}
                                           alElegirMoneda={(m) => cambiar((x) => { x.moneda_local = m; })} />}
              {paso === 2 && (
                <div className='bienvenida__bloques'>
                  <BloqueCobro reglas={borrador} cambiar={cambiar} alcancias={alcancias} errorAlcancias={errorAlcancias} />
                  <BloqueBolsillos reglas={borrador} cambiar={cambiar} alcancias={alcancias} />
                </div>
              )}
              {paso === 3 && <BloqueLimites reglas={borrador} cambiar={cambiar} />}
              {paso === 4 && <BloqueGastos reglas={borrador} cambiar={cambiar} />}
              {paso === 5 && <PasoPrueba borrador={borrador} />}
            </div>
            {conPalabras && <div className='bienvenida__lateral'><PanelEnPalabras reglas={borrador} alcancias={alcancias ?? []} /></div>}
          </div>

          {error && <p className='aviso aviso--error' role='alert'>{error}</p>}
          {paso === 5 && problemaBolsillos(borrador) && (
            <p className='campo-mandato__ayuda campo-mandato__ayuda--falta'>{problemaBolsillos(borrador)} Revísalo en el paso 2 antes de activarlo.</p>
          )}
          <nav className='bienvenida__navegacion' aria-label='Navegación del asistente'>
            {paso > 1 ? <Link to={`/bienvenida/${paso - 1}`} className='boton boton--contorno'>Atrás</Link> : <span />}
            {paso < 4 && <Link to={`/bienvenida/${paso + 1}`} className='boton boton--primario boton--flecha'>Seguir<Flecha /></Link>}
            {paso === 4 && <Link to='/bienvenida/5' className='boton boton--primario boton--flecha'>Probar mis reglas<Flecha /></Link>}
            {paso === 5 && (
              <button type='button' className='boton boton--primario' disabled={guardando || problemaBolsillos(borrador) !== null} onClick={() => void activar()}>
                {guardando ? "Activando…" : "Guardar y activar mi agente"}
              </button>
            )}
          </nav>
        </main>
      </div>
    </div>
  );
};

/** Onboarding de primera vez (/bienvenida/1…5): los bloques de Tu mandato, partidos en pasos. */
const BienvenidaPage = () => {
  const guardadas = useConsulta(reglasService.obtener, undefined, "No pude cargar tus reglas.");
  const alcancias = useConsulta(cuentaService.alcancias, undefined, "No pude leer tus alcancías de belo.");
  // La moneda de la cuenta: la del mandato si ya lo guardó; si no, donde tiene más saldo en belo.
  const cuenta = useConsulta(() => cuentaService.cotizaciones());
  if (!guardadas.datos || (cuenta.cargando && !cuenta.datos && !cuenta.error)) {
    return (
      <div className='bienvenida'>
        {guardadas.error ? <p className='aviso aviso--error'>{guardadas.error}</p> : <div className='panel esqueleto esqueleto--alto' aria-label='Preparando tus reglas…' />}
      </div>
    );
  }
  return <Asistente guardadas={guardadas.datos} alcancias={alcancias.datos} errorAlcancias={alcancias.error}
                    monedaSugerida={cuenta.datos?.moneda_local ?? null} />;
};

export default BienvenidaPage;
