import { useEffect, useRef } from "react";

/**
 * La moneda del cobro (el círculo de "USD 1.000" del reparto), ahora en 3D: tiene canto y dos
 * caras con el mismo valor, se balancea sola y cada tanto se da vuelta sobre su eje.
 *
 * - Pasar el mouse: se inclina hacia el cursor, se acerca y deja de darse vuelta.
 * - Tocar o hacer clic: gira media vuelta.
 * - Arrastrar de costado: la giras con el dedo; al soltar, sigue con el impulso y se asienta de frente.
 *
 * El giro usa un resorte (sin saltos): la moneda siempre termina de frente, así el valor se lee.
 * Es decorativa para el lector de pantalla: el monto ya está en la etiqueta de la ilustración.
 */

interface Props {
  moneda: string;
  /** El total ya formateado, sin la moneda ("1.000"). */
  total: string;
}

const CANTOS = [1, 2, 3, 4, 5, 6, 7];
/** Cada cuánto se da vuelta sola (ms). */
const CADA_VUELTA = 7000;

const Cara = ({ moneda, total, dorso = false }: Props & { dorso?: boolean }) => (
  <span className={`moneda__cara ${dorso ? "moneda__cara--dorso" : ""}`}>
    <span className='moneda__codigo'>{moneda}</span>
    <span className={`moneda__total cifra ${total.length > 6 ? "moneda__total--largo" : ""}`}>{total}</span>
  </span>
);

const MonedaCobro = ({ moneda, total }: Props) => {
  const raiz = useRef<HTMLDivElement>(null);
  const cuerpo = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = raiz.current;
    const c = cuerpo.current;
    if (!el || !c) return;
    const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // ── Estado físico ──
    let cara = 0;          // ángulo de reposo (múltiplo de 180): la cara que mira al frente
    let angulo = 0;        // ángulo actual del giro
    let vel = 0;           // velocidad del giro (grados/s)
    let amplitud = 16;     // balanceo propio
    let hx = 0, hy = 0;    // inclinación hacia el cursor
    let objHx = 0, objHy = 0;
    let encima = false;
    let arrastre: { x: number; angulo: number; ultimoX: number; ultimoT: number; movio: boolean } | null = null;
    let proximaVuelta = performance.now() + CADA_VUELTA * 0.6;
    let visible = true;
    let cuadro = 0;
    let anterior = performance.now();

    const pintar = (ry: number, rx: number) => {
      c.style.transform = `rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
      const rad = (ry * Math.PI) / 180;
      // El reflejo recorre la cara según el ángulo; la sombra se angosta cuando la moneda se pone de canto
      el.style.setProperty("--luz", `${(50 - Math.sin(rad) * 70).toFixed(1)}%`);
      el.style.setProperty("--ancho-sombra", (0.45 + 0.55 * Math.abs(Math.cos(rad))).toFixed(3));
    };

    if (reducido) {
      pintar(-14, 10);
      const voltear = () => { cara += 180; pintar(cara - 14, 10); };
      el.addEventListener("click", voltear);
      return () => el.removeEventListener("click", voltear);
    }

    const paso = (ahora: number) => {
      cuadro = 0;
      const dt = Math.min((ahora - anterior) / 1000, 0.05);
      anterior = ahora;
      const t = ahora / 1000;

      if (!arrastre && !encima && ahora > proximaVuelta) {
        cara += 180;
        proximaVuelta = ahora + CADA_VUELTA;
      }
      if (!arrastre) {
        // Resorte apenas subamortiguado: llega con un asentamiento suave, sin rebotes visibles
        const k = 34;
        const amortiguacion = 2 * Math.sqrt(k) * 0.82;
        vel += (k * (cara - angulo) - amortiguacion * vel) * dt;
        angulo += vel * dt;
      }
      amplitud += ((encima || arrastre ? 5 : 16) - amplitud) * (1 - Math.exp(-3 * dt));
      hx += (objHx - hx) * (1 - Math.exp(-8 * dt));
      hy += (objHy - hy) * (1 - Math.exp(-8 * dt));

      const ry = angulo + amplitud * Math.sin(t * 0.9) + hx * 26;
      const rx = 10 + 3 * Math.sin(t * 0.6) - hy * 16;
      pintar(ry, rx);
      if (visible) cuadro = requestAnimationFrame(paso);
    };
    const arrancar = () => {
      if (!cuadro && visible) { anterior = performance.now(); cuadro = requestAnimationFrame(paso); }
    };

    // ── Interacción ──
    const mover = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      if (e.pointerType === "mouse") {
        objHx = Math.max(-1, Math.min(1, ((e.clientX - r.left) / r.width - 0.5) * 2));
        objHy = Math.max(-1, Math.min(1, ((e.clientY - r.top) / r.height - 0.5) * 2));
      }
      if (!arrastre) return;
      const dx = e.clientX - arrastre.x;
      if (!arrastre.movio && Math.abs(dx) > 4) {
        arrastre.movio = true;
        el.setPointerCapture(e.pointerId);
        el.classList.add("moneda--arrastrando");
      }
      if (arrastre.movio) {
        const nuevo = arrastre.angulo + dx * 0.9;
        const dtm = Math.max((e.timeStamp - arrastre.ultimoT) / 1000, 0.008);
        vel = vel * 0.6 + ((nuevo - angulo) / dtm) * 0.4;
        angulo = nuevo;
        arrastre.ultimoX = e.clientX;
        arrastre.ultimoT = e.timeStamp;
      }
    };
    const bajar = (e: PointerEvent) => {
      if (e.button !== 0) return;
      arrastre = { x: e.clientX, angulo, ultimoX: e.clientX, ultimoT: e.timeStamp, movio: false };
    };
    const soltar = (e: PointerEvent) => {
      const a = arrastre;
      arrastre = null;
      el.classList.remove("moneda--arrastrando");
      if (!a) return;
      if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
      if (a.movio) {
        // Con el impulso del dedo, termina en la cara más cercana a donde iba
        cara = Math.round((angulo + vel * 0.28) / 180) * 180;
      } else {
        cara += 180;
        el.classList.remove("moneda--pulso");
        void el.offsetWidth;   // reinicia la animación del pulso
        el.classList.add("moneda--pulso");
      }
      proximaVuelta = performance.now() + CADA_VUELTA;
    };
    const entrar = (e: PointerEvent) => { if (e.pointerType === "mouse") encima = true; };
    const salir = () => { encima = false; objHx = 0; objHy = 0; };

    el.addEventListener("pointermove", mover);
    el.addEventListener("pointerdown", bajar);
    el.addEventListener("pointerup", soltar);
    el.addEventListener("pointercancel", soltar);
    el.addEventListener("pointerenter", entrar);
    el.addEventListener("pointerleave", salir);

    // Fuera de pantalla no se anima
    const observador = new IntersectionObserver(([entrada]) => {
      visible = entrada.isIntersecting;
      if (visible) arrancar();
    });
    observador.observe(el);
    arrancar();

    return () => {
      cancelAnimationFrame(cuadro);
      observador.disconnect();
      el.removeEventListener("pointermove", mover);
      el.removeEventListener("pointerdown", bajar);
      el.removeEventListener("pointerup", soltar);
      el.removeEventListener("pointercancel", soltar);
      el.removeEventListener("pointerenter", entrar);
      el.removeEventListener("pointerleave", salir);
    };
  }, []);

  return (
    <div ref={raiz} className='moneda' aria-hidden='true'>
      <span className='moneda__sombra' />
      <div ref={cuerpo} className='moneda__cuerpo'>
        {CANTOS.map((n) => <span key={n} className={`moneda__canto moneda__canto--${n}`} />)}
        <Cara moneda={moneda} total={total} />
        <Cara moneda={moneda} total={total} dorso />
      </div>
    </div>
  );
};

export default MonedaCobro;
