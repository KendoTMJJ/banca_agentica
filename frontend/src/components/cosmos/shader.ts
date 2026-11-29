/**
 * Shaders del cosmos. Un solo pase de pantalla completa, dibujado por capas dentro del shader:
 *   1. fondo espacial (estrellas y bruma violeta)
 *   2. la Tierra (continentes, luces de ciudad, nubes, día y noche)
 *   3. atmósfera, halo, órbitas y destello
 * Los colores llegan como uniforms leídos de los tokens CSS (variables.css): el shader no define paleta.
 */

export const VERTICE = `
attribute vec2 aPos;
void main() { gl_Position = vec4(aPos, 0.0, 1.0); }
`;

export const FRAGMENTO = `
precision highp float;

uniform vec2 uRes;          // tamaño del lienzo en px
uniform float uTiempo;      // segundos
uniform float uEscala;      // px del lienzo por px CSS
uniform vec2 uCentro;       // centro del planeta en px (origen abajo a la izquierda)
uniform float uRadio;       // radio en px
uniform vec2 uFoco;         // longitud y latitud (rad) que miran al frente
uniform vec3 uLuz;          // dirección de la luz en el espacio de la vista
uniform vec2 uEnfasis;      // región resaltada: longitud y latitud (rad)
uniform float uEnfasisFuerza;
uniform vec2 uOrbita;       // inclinación (rad) y fuerza de las órbitas
uniform vec2 uHalo;         // halo ambiental, en fracción del lienzo
uniform float uMovimiento;  // 0 = movimiento reducido

uniform vec3 cFondo;        // --bg
uniform vec3 cProfundo;     // tonos del degradado belo
uniform vec3 cOceano;
uniform vec3 cMarca;        // --belo
uniform vec3 cAtmosfera;    // --belo-light
uniform vec3 cClaro;        // --belo-soft
uniform vec3 cLuces;        // --hecho
uniform vec3 cAcento;       // el acento de la pestaña (--hecho, --espera o --belo-light)

uniform sampler2D uTierra;  // r = tierra, g = luces de ciudad, b = costa

const float PI = 3.14159265;

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float hash3(vec3 p) { return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }

float ruido(vec3 p) {
  vec3 i = floor(p);
  vec3 f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  float a = mix(mix(hash3(i), hash3(i + vec3(1, 0, 0)), f.x), mix(hash3(i + vec3(0, 1, 0)), hash3(i + vec3(1, 1, 0)), f.x), f.y);
  float b = mix(mix(hash3(i + vec3(0, 0, 1)), hash3(i + vec3(1, 0, 1)), f.x), mix(hash3(i + vec3(0, 1, 1)), hash3(i + vec3(1, 1, 1)), f.x), f.y);
  return mix(a, b, f.z);
}

// Tres octavas: suficiente para nubes suaves y liviano para gráficos integrados
float fbm(vec3 p) {
  float v = 0.0;
  float amp = 0.5;
  for (int i = 0; i < 3; i++) { v += amp * ruido(p); p *= 2.03; amp *= 0.5; }
  return v / 0.875;
}

vec3 desdeLatLon(float lon, float lat) {
  return vec3(cos(lat) * sin(lon), sin(lat), cos(lat) * cos(lon));
}

// ── Capa 1: fondo espacial ────────────────────────────────────────────────────────────────
vec3 fondo(vec2 frag, float r) {
  vec2 uv = frag / uRes;
  vec3 col = cFondo;
  // Bruma violeta alrededor del planeta: el mismo tono profundo del degradado belo
  col += cProfundo * 0.30 * exp(-max(r - 1.0, 0.0) * 2.6);
  // Halo ambiental que se desplaza con la pestaña
  float h = length((uv - uHalo) * vec2(uRes.x / uRes.y, 1.0));
  col += mix(cMarca, cAcento, 0.35) * 0.10 * exp(-h * h * 3.2);
  // Estrellas: pocas, finas, con un parpadeo lento
  float tam = 2.6 * uEscala;
  vec2 celda = floor(frag / tam);
  float s = hash(celda);
  if (s > 0.9955) {
    vec2 centro = (celda + 0.5 + (vec2(hash(celda + 3.1), hash(celda + 7.7)) - 0.5) * 0.6) * tam;
    float d = length(frag - centro) / uEscala;
    float brillo = (0.35 + 0.65 * hash(celda + 1.3)) * (0.75 + 0.25 * sin(uTiempo * uMovimiento * (0.6 + s * 2.0) + s * 90.0));
    col += mix(cClaro, vec3(1.0), 0.4) * brillo * exp(-d * d * 1.6) * 0.75;
  }
  return col;
}

// ── Capa 2: la Tierra ─────────────────────────────────────────────────────────────────────
vec3 planeta(vec2 p, vec3 L, out float cobertura) {
  float r2 = dot(p, p);
  vec3 n = vec3(p, sqrt(max(1.0 - r2, 0.0)));

  // Girar la esfera: la latitud del foco hacia el frente, después la longitud (con el giro lento)
  float cl = cos(uFoco.y), sl = sin(uFoco.y);
  vec3 q = vec3(n.x, n.y * cl + n.z * sl, -n.y * sl + n.z * cl);
  float lat = asin(clamp(q.y, -1.0, 1.0));
  float lon = atan(q.x, q.z) + uFoco.x;
  vec2 uv = vec2(fract(lon / (2.0 * PI) + 0.5), 0.5 - lat / PI);
  vec3 t = texture2D(uTierra, uv).rgb;
  float tierra = t.r;
  vec3 mundo = desdeLatLon(lon, lat);

  float ndl = dot(n, L);
  float dia = smoothstep(-0.12, 0.42, ndl);
  float noche = 1.0 - smoothstep(-0.28, 0.12, ndl);

  // Superficie: océano casi negro con tinte belo; continentes un violeta más claro
  vec3 oceano = mix(cFondo, cOceano, 0.9);
  vec3 suelo = mix(cProfundo, cMarca, 0.32);
  // Relieve: variación suave dentro de los continentes para que el lado de día no sea plano
  float relieve = ruido(mundo * 9.0) * 0.65 + ruido(mundo * 23.0) * 0.35;
  suelo *= 0.7 + 0.6 * relieve;
  vec3 superficie = mix(oceano, suelo, tierra);
  vec3 col = superficie * (0.16 + 0.85 * max(ndl, 0.0)) * mix(0.55, 1.0, dia);
  col += mix(cClaro, cAtmosfera, 0.5) * tierra * pow(max(ndl, 0.0), 1.5) * 0.10 * relieve;

  // Nubes: se mueven despacio; de día iluminan, de noche tapan algunas luces
  vec3 pn = mundo * 3.2 + vec3(uTiempo * 0.012 * uMovimiento, 0.0, uTiempo * 0.006 * uMovimiento);
  float nube = smoothstep(0.52, 0.82, fbm(pn)) * 0.85;

  // Región resaltada por la pestaña
  vec3 e = desdeLatLon(uEnfasis.x, uEnfasis.y);
  float enf = smoothstep(0.80, 1.0, dot(mundo, e)) * uEnfasisFuerza;

  // Luces de ciudad: el verde neón de "hecho", solo del lado de la noche
  float luces = t.g * (1.0 - nube * 0.55);
  col += cLuces * luces * noche * (1.25 + enf * 0.8);
  col += mix(cLuces, vec3(1.0), 0.35) * pow(t.g, 2.0) * noche * 0.35;

  // Costas: un trazo fino de acento, más visible en la región resaltada
  col += mix(cAtmosfera, cAcento, enf) * t.b * (0.05 + 0.35 * enf) * (0.35 + 0.65 * noche);
  col += cAcento * enf * 0.05 * (1.0 - tierra * 0.5);

  col = mix(col, mix(cAtmosfera, cClaro, 0.5) * (0.10 + 0.55 * max(ndl, 0.0)), nube * dia * 0.32);

  // Reflejo del sol sobre el océano
  vec3 medio = normalize(L + vec3(0.0, 0.0, 1.0));
  col += mix(cClaro, vec3(1.0), 0.3) * pow(max(dot(n, medio), 0.0), 220.0) * (1.0 - tierra) * dia * 0.35;

  // Terminador: una franja violeta donde amanece
  float term = exp(-pow(ndl * 6.0, 2.0));
  col += cAtmosfera * term * 0.10;

  // Atmósfera vista desde adentro del disco (fresnel), más fuerte del lado iluminado
  float fres = pow(1.0 - n.z, 2.4);
  float borde = smoothstep(-0.35, 0.65, ndl);
  col += cAtmosfera * fres * (0.16 + 0.9 * borde);
  col += mix(cClaro, vec3(1.0), 0.5) * pow(1.0 - n.z, 7.0) * borde * 0.9;

  float r = sqrt(r2);
  cobertura = 1.0 - smoothstep(1.0 - 1.5 / uRadio, 1.0, r);
  return col;
}

// ── Capa 3: atmósfera exterior, órbitas y destello ────────────────────────────────────────
vec3 atmosfera(vec2 p, vec3 L, float r) {
  float d = max(r - 1.0, 0.0);
  float mira = smoothstep(-0.7, 1.0, dot(normalize(p + 1e-5), normalize(L.xy + 1e-5)));
  float glow = exp(-d * 14.0) * 0.7 + exp(-d * 4.5) * 0.11;
  return cAtmosfera * glow * (0.18 + 1.0 * mira) * step(1.0 - 1.5 / uRadio, r);
}

// Una órbita elíptica alrededor del planeta con un punto que la recorre y deja estela
vec3 orbita(vec2 p, float a, float b, float giro, float vel, float fase, vec3 color, float r) {
  float c = cos(-giro), s = sin(-giro);
  vec2 q = vec2(c * p.x - s * p.y, s * p.x + c * p.y);
  float f = (q.x * q.x) / (a * a) + (q.y * q.y) / (b * b) - 1.0;
  vec2 g = vec2(2.0 * q.x / (a * a), 2.0 * q.y / (b * b));
  float dist = abs(f) / max(length(g), 1e-4) * uRadio / uEscala;   // en px CSS
  float linea = exp(-dist * dist / 1.1);
  // La mitad de atrás queda oculta por el planeta
  float detras = step(0.0, q.y) * (1.0 - smoothstep(0.985, 1.0, r));
  float ang = atan(q.y / b, q.x / a);
  float punto = uTiempo * vel * uMovimiento + fase;
  float estela = exp(-mod(punto - ang, 2.0 * PI) * 1.35);
  vec3 col = color * linea * (0.10 + 0.75 * estela) * (1.0 - detras) * uOrbita.y;
  // El punto que viaja, con brillo
  vec2 pos = vec2(a * cos(punto), b * sin(punto));
  float dp = length(q - pos) * uRadio / uEscala;
  float visible = 1.0 - step(0.0, sin(punto)) * (1.0 - smoothstep(0.985, 1.0, r));
  col += mix(color, vec3(1.0), 0.55) * (exp(-dp * dp / 6.0) + exp(-dp / 9.0) * 0.35) * visible * uOrbita.y;
  return col;
}

vec3 destello(vec2 frag, vec3 L) {
  vec2 dir = normalize(L.xy + 1e-5);
  vec2 sol = uCentro + dir * uRadio * 1.0;
  vec2 d = (frag - sol) / uEscala;
  float atras = smoothstep(0.35, -0.35, L.z);
  float nucleo = exp(-dot(d, d) / 260.0);
  float raya = exp(-d.y * d.y / 7.0) * exp(-abs(d.x) / 170.0);
  return mix(cClaro, vec3(1.0), 0.6) * (nucleo * 0.85 + raya * 0.28) * atras;
}

void main() {
  vec2 frag = gl_FragCoord.xy;
  vec2 p = (frag - uCentro) / uRadio;
  float r = length(p);
  vec3 L = normalize(uLuz);

  vec3 col = fondo(frag, r);

  if (r < 1.0) {
    float cobertura;
    vec3 tierra = planeta(p, L, cobertura);
    col = mix(col, tierra, cobertura);
  }

  col += atmosfera(p, L, r);
  col += orbita(p, 1.42, 0.30, uOrbita.x, 0.10, 0.0, cAtmosfera, r);
  col += orbita(p, 1.18, 0.62, uOrbita.x + 0.55, -0.065, 2.4, cAcento, r) * 0.7;
  col += destello(frag, L);

  // Grano muy leve: evita bandas en los degradados oscuros
  col += (hash(frag + fract(uTiempo)) - 0.5) / 255.0;
  gl_FragColor = vec4(col, 1.0);
}
`;
