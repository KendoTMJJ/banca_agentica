import type { EstadoCosmos } from "./estados";
import { FRAGMENTO, VERTICE } from "./shader";

/**
 * Motor WebGL del cosmos, sin dependencias. Dibuja un pase de pantalla completa e interpola el
 * estado de la pestaña con un suavizado exponencial (el planeta se desplaza, gira y cambia de luz).
 * Quieto, dibuja a ~30 cuadros por segundo; durante una transición, a todos los que dé la pantalla.
 */

export interface Cosmos {
  fijar: (estado: EstadoCosmos) => void;
  destruir: () => void;
}

interface Opciones {
  /** prefers-reduced-motion: sin giro ni parpadeo, los cambios de pestaña son directos. */
  reducido: boolean;
  /** Se llama cuando el planeta ya tiene sus continentes (para mostrarlo con un fundido). */
  alListo?: () => void;
}

type Vec = number[];

const GRADO = Math.PI / 180;
/** Giro propio del planeta: una vuelta cada ~9 minutos. */
/** Cada cuántos ms se dibuja el planeta quieto (~12 por segundo). */
const CUADRO_QUIETO_MS = 80;
const GIRO = 0.0115;
/** Qué tan rápido llega al estado nuevo (1/s): ~1,8 s en asentarse. */
const SUAVIDAD = 2.1;

function rgb(token: string, estilos: CSSStyleDeclaration, respaldo: Vec): Vec {
  const valor = estilos.getPropertyValue(token).trim();
  const hex = /^#([0-9a-f]{6})$/i.exec(valor)?.[1];
  if (!hex) return respaldo;
  return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
}

/** Los colores salen de los tokens de variables.css. */
function leerPaleta() {
  const e = getComputedStyle(document.documentElement);
  return {
    cFondo: rgb("--bg", e, [0.06, 0.06, 0.06]),
    cProfundo: rgb("--cosmos-profundo", e, [0.11, 0.04, 0.34]),
    cOceano: rgb("--cosmos-oceano", e, [0.04, 0.016, 0.094]),
    cMarca: rgb("--belo", e, [0.345, 0.094, 0.843]),
    cAtmosfera: rgb("--belo-light", e, [0.608, 0.42, 1]),
    cClaro: rgb("--belo-soft", e, [0.85, 0.78, 1]),
    cLuces: rgb("--hecho", e, [0.3, 0.94, 0.66]),
    acentos: {
      "--belo-light": rgb("--belo-light", e, [0.608, 0.42, 1]),
      "--hecho": rgb("--hecho", e, [0.3, 0.94, 0.66]),
      "--espera": rgb("--espera", e, [1, 0.76, 0.3]),
    } as Record<EstadoCosmos["acento"], Vec>,
  };
}

function compilar(gl: WebGLRenderingContext, tipo: number, fuente: string): WebGLShader | null {
  const s = gl.createShader(tipo);
  if (!s) return null;
  gl.shaderSource(s, fuente);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
    console.warn("[cosmos] shader:", gl.getShaderInfoLog(s));
    return null;
  }
  return s;
}

/** Todo lo que se interpola, en un solo vector numérico. */
function aVector(e: EstadoCosmos, acento: Vec): Vec {
  return [
    e.centro[0], e.centro[1], e.radio,
    e.foco[0] * GRADO, e.foco[1] * GRADO,
    e.luz[0], e.luz[1], e.luz[2],
    e.enfasis[0] * GRADO, e.enfasis[1] * GRADO, e.enfasis[2],
    e.orbita[0] * GRADO, e.orbita[1],
    e.halo[0], e.halo[1],
    ...acento,
  ];
}

/** Celular: el planeta baja y se centra para no quedar detrás del contenido. */
function ajustarAlAncho(v: Vec, ancho: number): Vec {
  if (ancho >= 760) return v;
  const c = [...v];
  c[0] = 0.5 + (v[0] - 0.5) * 0.35;
  c[1] = Math.max(v[1], 1.0) + 0.06;
  c[2] = v[2] * 1.05;
  return c;
}

export function crearCosmos(lienzo: HTMLCanvasElement, urlTierra: string, opciones: Opciones): Cosmos | null {
  const gl = lienzo.getContext("webgl", { antialias: false, alpha: false, depth: false, stencil: false, powerPreference: "low-power" });
  if (!gl) return null;

  const vs = compilar(gl, gl.VERTEX_SHADER, VERTICE);
  const fs = compilar(gl, gl.FRAGMENT_SHADER, FRAGMENTO);
  const programa = gl.createProgram();
  if (!vs || !fs || !programa) return null;
  gl.attachShader(programa, vs);
  gl.attachShader(programa, fs);
  gl.linkProgram(programa);
  if (!gl.getProgramParameter(programa, gl.LINK_STATUS)) return null;
  gl.useProgram(programa);

  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const aPos = gl.getAttribLocation(programa, "aPos");
  gl.enableVertexAttribArray(aPos);
  gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

  const u = (nombre: string) => gl.getUniformLocation(programa, nombre);
  const U = {
    res: u("uRes"), tiempo: u("uTiempo"), escala: u("uEscala"), centro: u("uCentro"), radio: u("uRadio"),
    foco: u("uFoco"), luz: u("uLuz"), enfasis: u("uEnfasis"), enfasisFuerza: u("uEnfasisFuerza"),
    orbita: u("uOrbita"), halo: u("uHalo"), movimiento: u("uMovimiento"), acento: u("cAcento"),
  };

  const paleta = leerPaleta();
  for (const clave of ["cFondo", "cProfundo", "cOceano", "cMarca", "cAtmosfera", "cClaro", "cLuces"] as const) {
    gl.uniform3fv(u(clave), paleta[clave]);
  }

  // Textura: mientras carga, un píxel vacío (el planeta se ve sin continentes, por eso entra con fundido)
  const textura = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, textura);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, 1, 1, 0, gl.RGB, gl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0]));
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.uniform1i(u("uTierra"), 0);

  let vivo = true;
  const imagen = new Image();
  imagen.decoding = "async";
  imagen.onload = () => {
    if (!vivo) return;
    gl.bindTexture(gl.TEXTURE_2D, textura);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, imagen);
    pedirCuadro(true);
    opciones.alListo?.();
  };
  imagen.src = urlTierra;

  // ── Tamaño ──
  let escala = 1;
  const medir = () => {
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    const ancho = lienzo.clientWidth || window.innerWidth;
    // Resolución del lienzo: el planeta es suave y difuso, no necesita píxeles nítidos.
    escala = dpr * (ancho < 760 ? 0.5 : 0.6);
    lienzo.width = Math.max(1, Math.round(ancho * escala));
    lienzo.height = Math.max(1, Math.round((lienzo.clientHeight || window.innerHeight) * escala));
    gl.viewport(0, 0, lienzo.width, lienzo.height);
    pedirCuadro(true);
  };
  const observador = new ResizeObserver(medir);
  observador.observe(lienzo);

  // ── Estado e interpolación ──
  let actual: Vec | null = null;
  let objetivo: Vec | null = null;
  let quieto = false;

  const dibujar = (t: number) => {
    if (!actual) return;
    const w = lienzo.width, h = lienzo.height;
    const v = ajustarAlAncho(actual, lienzo.clientWidth || window.innerWidth);
    const lado = Math.max(w, h);
    const giro = opciones.reducido ? 0 : t * GIRO;
    gl.uniform2f(U.res, w, h);
    gl.uniform1f(U.tiempo, t);
    gl.uniform1f(U.escala, escala);
    gl.uniform2f(U.centro, v[0] * w, (1 - v[1]) * h);
    gl.uniform1f(U.radio, v[2] * lado);
    gl.uniform2f(U.foco, v[3] + giro, v[4]);
    gl.uniform3f(U.luz, v[5], v[6], v[7]);
    gl.uniform2f(U.enfasis, v[8], v[9]);
    gl.uniform1f(U.enfasisFuerza, v[10]);
    gl.uniform2f(U.orbita, v[11], v[12]);
    gl.uniform2f(U.halo, v[13], 1 - v[14]);
    gl.uniform1f(U.movimiento, opciones.reducido ? 0 : 1);
    gl.uniform3f(U.acento, v[15], v[16], v[17]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };

  let cuadro = 0;
  let anterior = 0;
  let ultimoDibujo = 0;
  const inicio = performance.now();

  const paso = (ahora: number) => {
    cuadro = 0;
    if (!vivo || !actual || !objetivo) return;
    const dt = Math.min((ahora - anterior) / 1000, 0.1);
    anterior = ahora;
    const k = 1 - Math.exp(-SUAVIDAD * dt);
    let distancia = 0;
    for (let i = 0; i < actual.length; i++) {
      const d = objetivo[i] - actual[i];
      actual[i] += d * k;
      distancia = Math.max(distancia, Math.abs(d));
    }
    const enTransicion = distancia > 0.0005;
    // Quieto, ~12 cuadros por segundo alcanzan para un giro tan lento (antes ~30: pesaba en
    // gráficas integradas). En una transición entre pestañas se dibuja cada cuadro.
    if (enTransicion || ahora - ultimoDibujo > CUADRO_QUIETO_MS) {
      dibujar((ahora - inicio) / 1000);
      ultimoDibujo = ahora;
    }
    if (opciones.reducido && !enTransicion) { quieto = true; return; }
    cuadro = requestAnimationFrame(paso);
  };

  function pedirCuadro(forzar = false) {
    if (!vivo) return;
    if (opciones.reducido && actual) {
      if (forzar || quieto) dibujar(0);
      return;
    }
    if (!cuadro) {
      anterior = performance.now();
      cuadro = requestAnimationFrame(paso);
    }
  }

  const perdido = (e: Event) => { e.preventDefault(); vivo = false; cancelAnimationFrame(cuadro); };
  lienzo.addEventListener("webglcontextlost", perdido);

  return {
    fijar(estado) {
      const v = aVector(estado, paleta.acentos[estado.acento]);
      if (!actual) {
        actual = [...v];
      } else {
        // La longitud llega por el camino más corto
        const d = v[3] - actual[3];
        v[3] = actual[3] + (((d + Math.PI) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
      }
      objetivo = v;
      if (opciones.reducido) {
        // Sin animación: el estado nuevo se aplica de una vez
        actual = [...v];
        dibujar(0);
        return;
      }
      pedirCuadro();
    },
    destruir() {
      vivo = false;
      cancelAnimationFrame(cuadro);
      observador.disconnect();
      lienzo.removeEventListener("webglcontextlost", perdido);
      imagen.onload = null;
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
