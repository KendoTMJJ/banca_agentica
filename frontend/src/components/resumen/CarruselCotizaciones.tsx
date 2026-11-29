import { useEffect, useRef, useState } from "react";
import type { CotizacionActivo, Cotizaciones } from "../../interfaces/cuenta/cuenta.interface";
import Bandera from "../shared/Bandera";

/**
 * Cotizaciones como carrusel: una cinta que avanza sola hacia la izquierda y se mueve
 * arrastrándola. "Ver todas" sigue mostrando la grilla completa.
 * Mismos datos y textos que PanelCotizaciones (el componente anterior, que queda intacto).
 */

const PAIS: Record<string, string> = { ARGt: "AR", BRAt: "BR", MEXt: "MX", CHLt: "CL", COLt: "CO", PERt: "PE", BOLt: "BO" };

/** "3441.24" → "3.441,24"; menos de 1 lleva 4 decimales ("0,0005"). */
function cifra(valor: string | null): string {
  const n = Number(valor);
  if (valor === null || !Number.isFinite(n)) return "—";
  const decimales = n < 1 ? 4 : 2;
  return new Intl.NumberFormat("es-AR", { minimumFractionDigits: decimales, maximumFractionDigits: decimales }).format(n);
}

function porcentaje(valor: string): string {
  return new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 }).format(Number(valor));
}

const Glifo = ({ activo }: { activo: string }) => {
  const dolar = activo === "USDT" || activo === "USDC";
  if (!dolar && PAIS[activo]) {
    return (
      <span className='cotiza__glifo cotiza__glifo--bandera' aria-hidden='true'>
        <Bandera moneda={activo} tamano={38} />
      </span>
    );
  }
  return (
    <span className={`cotiza__glifo ${dolar ? `cotiza__glifo--${activo.toLowerCase()}` : ""}`} aria-hidden='true'>
      {dolar ? "$" : activo.slice(0, 2)}
    </span>
  );
};

/** El contenido de una tarjeta: el mismo que tenía el panel anterior. */
const Contenido = ({ fila, token }: { fila: CotizacionActivo; token: string }) => (
  <>
    <div className='cotiza__cabeza'>
      <Glifo activo={fila.activo} />
      <span className='cotiza__activo'>{fila.activo}</span>
      <span className='cotiza__nombre'>{fila.nombre}</span>
    </div>
    <dl className='cotiza__precios'>
      <div className='cotiza__precio'>
        <dt>Vendes a</dt>
        <dd><span className='cifra'>{cifra(fila.vendes)}</span> <span className='cotiza__unidad'>{token}</span></dd>
      </div>
      <div className='cotiza__precio'>
        <dt>Compras a</dt>
        <dd><span className='cifra'>{cifra(fila.compras)}</span> <span className='cotiza__unidad'>{token}</span></dd>
      </div>
    </dl>
    {fila.diferencia_pct && (
      <p className='cotiza__margen'>Entre comprar y vender hay {porcentaje(fila.diferencia_pct)} % de diferencia</p>
    )}
  </>
);

/** Velocidad del avance continuo hacia la izquierda (px/s). */
const VELOCIDAD = 36;

const movimientoReducido = () =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * El carrusel: una cinta que avanza sola hacia la izquierda, sin fin (las tarjetas se repiten).
 * La única forma de moverlo es arrastrarlo (mouse o dedo); al soltar sigue con el impulso y
 * retoma su marcha. La tarjeta más cerca del centro queda resaltada.
 */
const Carrusel = ({ filas, token }: { filas: CotizacionActivo[]; token: string }) => {
  const ventana = useRef<HTMLDivElement>(null);
  const riel = useRef<HTMLDivElement>(null);
  const [copias, setCopias] = useState(3);

  useEffect(() => {
    const v = ventana.current;
    const r = riel.current;
    if (!v || !r) return;
    const reducido = movimientoReducido();

    let ancho = 0;       // ancho de una tarjeta
    let paso = 1;        // tarjeta + separación
    let anchoSet = 1;    // una vuelta completa (todas las tarjetas una vez)
    let x = 0;           // corrimiento del riel (px, siempre entre -anchoSet y 0)
    let vel = reducido ? 0 : -VELOCIDAD;
    let arrastre: { x0: number; desde: number; ultimoX: number; ultimoT: number; movio: boolean } | null = null;
    let visible = true;
    let cuadro = 0;
    let anterior = performance.now();
    let cercana: HTMLElement | null = null;

    const tarjetas = () => Array.from(r.querySelectorAll<HTMLElement>(".carrusel__tarjeta"));

    const medir = () => {
      const t = r.querySelector<HTMLElement>(".carrusel__tarjeta");
      if (!t) return;
      ancho = t.offsetWidth;
      paso = ancho + (parseFloat(getComputedStyle(r).columnGap) || 0);
      anchoSet = paso * filas.length;
      // Copias suficientes para cubrir la ventana más una vuelta de margen
      setCopias(Math.max(2, Math.ceil(v.clientWidth / anchoSet) + 2));
    };

    const envolver = () => {
      while (x <= -anchoSet) { x += anchoSet; if (arrastre) arrastre.desde += anchoSet; }
      while (x > 0) { x -= anchoSet; if (arrastre) arrastre.desde -= anchoSet; }
    };

    const pintar = () => {
      r.style.transform = `translate3d(${x.toFixed(2)}px, 0, 0)`;
      const centro = v.clientWidth / 2;
      let mejor: HTMLElement | null = null;
      let menor = Infinity;
      tarjetas().forEach((t, i) => {
        const d = (i * paso + ancho / 2 + x - centro) / paso;
        const ad = Math.min(Math.abs(d), 1.5);
        t.style.setProperty("--ad", ad.toFixed(3));
        if (Math.abs(d) < menor) { menor = Math.abs(d); mejor = t; }
      });
      if (mejor !== cercana) {
        cercana?.classList.remove("carrusel__tarjeta--activa");
        (mejor as HTMLElement | null)?.classList.add("carrusel__tarjeta--activa");
        cercana = mejor;
      }
    };

    const paso_ = (ahora: number) => {
      cuadro = 0;
      const dt = Math.min((ahora - anterior) / 1000, 0.05);
      anterior = ahora;
      if (!arrastre) {
        // Después de soltar, el impulso se apaga y vuelve, sin saltos, a su marcha hacia la izquierda
        const objetivo = reducido ? 0 : -VELOCIDAD;
        vel += (objetivo - vel) * (1 - Math.exp(-2.2 * dt));
        x += vel * dt;
      }
      envolver();
      pintar();
      if (visible) cuadro = requestAnimationFrame(paso_);
    };
    const arrancar = () => {
      if (!cuadro && visible) { anterior = performance.now(); cuadro = requestAnimationFrame(paso_); }
    };

    // ── Arrastre (mouse y dedo) ──
    const bajar = (e: PointerEvent) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      arrastre = { x0: e.clientX, desde: x, ultimoX: e.clientX, ultimoT: e.timeStamp, movio: false };
    };
    const mover = (e: PointerEvent) => {
      if (!arrastre) return;
      const dx = e.clientX - arrastre.x0;
      if (!arrastre.movio && Math.abs(dx) > 4) {
        arrastre.movio = true;
        v.setPointerCapture(e.pointerId);
        v.classList.add("carrusel__ventana--arrastrando");
      }
      if (!arrastre.movio) return;
      const dtm = Math.max((e.timeStamp - arrastre.ultimoT) / 1000, 0.008);
      vel = vel * 0.5 + ((e.clientX - arrastre.ultimoX) / dtm) * 0.5;
      arrastre.ultimoX = e.clientX;
      arrastre.ultimoT = e.timeStamp;
      x = arrastre.desde + dx;
      envolver();
      if (reducido || !cuadro) pintar();
    };
    const soltar = (e: PointerEvent) => {
      const a = arrastre;
      arrastre = null;
      v.classList.remove("carrusel__ventana--arrastrando");
      if (!a?.movio) return;
      if (v.hasPointerCapture(e.pointerId)) v.releasePointerCapture(e.pointerId);
      vel = Math.max(-2500, Math.min(2500, vel));
      if (reducido) vel = 0;
      arrancar();
    };

    v.addEventListener("pointerdown", bajar);
    v.addEventListener("pointermove", mover);
    v.addEventListener("pointerup", soltar);
    v.addEventListener("pointercancel", soltar);

    const tamano = new ResizeObserver(() => { medir(); pintar(); });
    tamano.observe(v);
    const vista = new IntersectionObserver(([entrada]) => {
      visible = entrada.isIntersecting;
      if (visible) arrancar();
    });
    vista.observe(v);
    // La primera medida llega con el primer aviso del ResizeObserver
    pintar();
    if (!reducido) arrancar();

    return () => {
      cancelAnimationFrame(cuadro);
      tamano.disconnect();
      vista.disconnect();
      v.removeEventListener("pointerdown", bajar);
      v.removeEventListener("pointermove", mover);
      v.removeEventListener("pointerup", soltar);
      v.removeEventListener("pointercancel", soltar);
    };
  }, [filas.length]);

  return (
    <div ref={ventana} className='carrusel carrusel__ventana' role='region' aria-roledescription='carrusel'
         aria-label={`Cotizaciones en ${token}. Avanza solo; arrástralo para moverlo.`}>
      <div ref={riel} className='carrusel__riel'>
        {Array.from({ length: copias }, (_, c) => (
          <ul key={c} id={c === 0 ? "lista-cotizaciones" : undefined} className='carrusel__lista' aria-hidden={c > 0 ? true : undefined}>
            {filas.map((f) => (
              <li key={f.activo} className='cotiza carrusel__tarjeta'>
                <span className='carrusel__brillo' aria-hidden='true' />
                <Contenido fila={f} token={token} />
              </li>
            ))}
          </ul>
        ))}
      </div>
    </div>
  );
};

interface Props {
  datos: Cotizaciones | null;
  error: string | null;
  cargando: boolean;
}

/** "Cotizaciones" como en la app de belo: cada activo en la moneda de la cuenta, "Vendes a" y "Compras a". */
const CarruselCotizaciones = ({ datos, error, cargando }: Props) => {
  const [todas, setTodas] = useState(false);
  const filas = datos?.cotizaciones ?? [];
  const token = datos?.token ?? "";

  return (
    <section className='cotizaciones' aria-labelledby='titulo-cotizaciones'>
      <div className='cotizaciones__cabecera'>
        <div>
          <h2 id='titulo-cotizaciones' className='cotizaciones__titulo'>Cotizaciones</h2>
          {datos && (
            <p className='cotizaciones__nota'>
              {datos.fuente === "api"
                ? `Precios de belo en ${datos.token}, la moneda de tu cuenta.`
                : `belo no respondió: es una tasa de respaldo en ${datos.token}, no la de ahora.`}
            </p>
          )}
        </div>
        {filas.length > 1 && (
          <button type='button' className='cotizaciones__ver' aria-expanded={todas} aria-controls='lista-cotizaciones'
                  onClick={() => setTodas((v) => !v)}>
            {todas ? "Ver en carrusel" : `Ver todas (${filas.length})`}
            <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.4'
                 strokeLinecap='round' strokeLinejoin='round' aria-hidden='true' className={todas ? "cotizaciones__flecha--arriba" : ""}>
              <path d='M9 5l7 7-7 7' />
            </svg>
          </button>
        )}
      </div>

      {error && !datos && <p className='aviso aviso--error'>{error}</p>}
      {cargando && !datos && <div className='cotizaciones__esqueleto esqueleto' aria-label='Leyendo las cotizaciones de belo…' />}
      {datos && filas.length === 0 && <p className='cotizaciones__nota'>belo no tiene cotizaciones para {datos.token} ahora.</p>}

      {filas.length > 0 && (todas ? (
        <ul id='lista-cotizaciones' className='cotizaciones__pista cotizaciones__pista--todas' aria-label={`Cotizaciones en ${token}`}>
          {filas.map((f) => <li key={f.activo} className='cotiza'><Contenido fila={f} token={token} /></li>)}
        </ul>
      ) : (
        <Carrusel filas={filas} token={token} />
      ))}
    </section>
  );
};

export default CarruselCotizaciones;
