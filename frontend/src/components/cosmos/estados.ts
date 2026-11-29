/**
 * Cómo se ve el cosmos en cada pestaña. El planeta es el mismo; cambia desde dónde le llega la
 * luz, qué región mira al frente, dónde está la órbita y el acento del ambiente. Todo se interpola:
 * al cambiar de pestaña el planeta se desplaza y gira despacio hasta el nuevo estado.
 *
 * Coordenadas: centro en fracción del viewport (x desde la izquierda, y desde arriba; > 1 queda
 * por debajo del borde). Radio en fracción del lado mayor del viewport. Ángulos en grados.
 * Luz: dirección en la vista (x derecha, y arriba, z hacia la persona); z negativa = contraluz.
 */

/** Token CSS del acento de cada estado: solo colores que ya usa la app. */
export type Acento = "--belo-light" | "--hecho" | "--espera";

export interface EstadoCosmos {
  centro: [number, number];
  radio: number;
  /** Longitud y latitud que miran al frente. */
  foco: [number, number];
  luz: [number, number, number];
  /** Región que se ilumina con el acento (longitud, latitud) y cuánto. */
  enfasis: [number, number, number];
  acento: Acento;
  /** Inclinación de las órbitas (grados) y su intensidad (0–1). */
  orbita: [number, number];
  /** Halo ambiental, en fracción del viewport. */
  halo: [number, number];
}

const RESUMEN: EstadoCosmos = {
  // El cobro llega: Latinoamérica de noche, con el amanecer entrando por la derecha
  centro: [0.8, 1.1], radio: 0.5, foco: [-38, -44], luz: [0.78, 0.42, -0.32],
  enfasis: [-60, -18, 0.55], acento: "--belo-light", orbita: [-20, 1], halo: [0.86, 0.22],
};

export const ESTADOS_COSMOS: Record<string, EstadoCosmos> = {
  resumen: RESUMEN,
  // Lo que espera tu OK: contraluz desde arriba y un halo ámbar sobre los Andes
  aprobaciones: {
    centro: [0.88, 1.0], radio: 0.44, foco: [-69, -35], luz: [0.3, 0.62, -0.72],
    enfasis: [-74, 4.7, 0.8], acento: "--espera", orbita: [8, 0.75], halo: [0.62, 0.08],
  },
  // Lo que ya pasó: el planeta baja y queda como un horizonte con el borde encendido
  actividad: {
    centro: [0.5, 1.38], radio: 0.6, foco: [-55, -51], luz: [-0.22, 0.55, -0.8],
    enfasis: [-46.6, -23.5, 0.6], acento: "--hecho", orbita: [2, 0.6], halo: [0.5, 0.72],
  },
  // Facturas: el planeta se va a la izquierda, contraluz del otro lado
  facturas: {
    centro: [0.12, 1.04], radio: 0.46, foco: [-70, -52], luz: [-0.8, 0.42, -0.3],
    enfasis: [-58.4, -34.6, 0.6], acento: "--belo-light", orbita: [24, 0.85], halo: [0.18, 0.2],
  },
  // Tu mandato: luz de costado, medio planeta de día y medio de noche
  mandato: {
    centro: [0.94, 0.62], radio: 0.4, foco: [-50, -25], luz: [-0.85, 0.3, 0.18],
    enfasis: [-70.6, -33.4, 0.5], acento: "--belo-light", orbita: [-34, 0.9], halo: [0.7, 0.5],
  },
  demo: {
    centro: [0.5, 1.3], radio: 0.42, foco: [-58, -53], luz: [0.08, 0.6, -0.8],
    enfasis: [-60, -15, 0.3], acento: "--espera", orbita: [0, 0.7], halo: [0.5, 0.8],
  },
  bienvenida: {
    centro: [0.78, 1.16], radio: 0.52, foco: [-61, -32], luz: [0.7, 0.5, -0.36],
    enfasis: [-74, 4.7, 0.6], acento: "--hecho", orbita: [-14, 1], halo: [0.8, 0.3],
  },
};

/** El estado de una ruta. Lo que no es una pestaña conocida usa el del Resumen. */
export function estadoDeRuta(ruta: string): EstadoCosmos {
  const clave = ruta.split("/").filter(Boolean)[0] ?? "resumen";
  return ESTADOS_COSMOS[clave] ?? RESUMEN;
}
