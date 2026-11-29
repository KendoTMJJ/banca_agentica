import { useId, type ReactNode } from "react";

/**
 * Bandera redonda del país de una moneda (o de un token de belo: ARGt, COLt…), como los círculos
 * de la app de belo. SVG propio: los emojis de banderas no se ven en Windows.
 * Es decorativa: el texto de al lado ya dice la moneda o el país.
 */

type Pais = "US" | "AR" | "BR" | "MX" | "CO" | "PE" | "CL" | "BO";

const PAIS_DE_MONEDA: Record<string, Pais> = {
  USD: "US", USDC: "US", USDT: "US",
  ARS: "AR", ARGt: "AR",
  BRL: "BR", BRAt: "BR",
  MXN: "MX", MEXt: "MX",
  COP: "CO", COLt: "CO",
  PEN: "PE", PERt: "PE",
  CLP: "CL", CHLt: "CL",
  BOB: "BO", BOLt: "BO",
};

/** El país de una moneda o token, o null si no tiene bandera. */
function paisDeMoneda(moneda: string | null | undefined): Pais | null {
  return moneda ? PAIS_DE_MONEDA[moneda] ?? null : null;
}

/* Colores oficiales de cada bandera: son parte del dibujo, no de la paleta de la interfaz. */
const DIBUJOS: Record<Pais, ReactNode> = {
  US: (
    <>
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <rect key={i} y={(24 / 7) * i} width='24' height={24 / 7} fill={i % 2 === 0 ? "#B22234" : "#FFFFFF"} />
      ))}
      <rect width='11' height={(24 / 7) * 4} fill='#3C3B6E' />
      <circle cx='3.5' cy='4' r='0.9' fill='#FFFFFF' />
      <circle cx='7.5' cy='4' r='0.9' fill='#FFFFFF' />
      <circle cx='5.5' cy='7.5' r='0.9' fill='#FFFFFF' />
      <circle cx='3.5' cy='11' r='0.9' fill='#FFFFFF' />
      <circle cx='7.5' cy='11' r='0.9' fill='#FFFFFF' />
    </>
  ),
  AR: (
    <>
      <rect width='24' height='24' fill='#74ACDF' />
      <rect y='8' width='24' height='8' fill='#FFFFFF' />
      <circle cx='12' cy='12' r='2.6' fill='#F6B40E' />
    </>
  ),
  BR: (
    <>
      <rect width='24' height='24' fill='#009C3B' />
      <polygon points='12,3.5 22,12 12,20.5 2,12' fill='#FFDF00' />
      <circle cx='12' cy='12' r='4.6' fill='#002776' />
    </>
  ),
  MX: (
    <>
      <rect width='8' height='24' fill='#006847' />
      <rect x='8' width='8' height='24' fill='#FFFFFF' />
      <rect x='16' width='8' height='24' fill='#CE1126' />
      <circle cx='12' cy='12' r='2.2' fill='#A6762A' />
    </>
  ),
  CO: (
    <>
      <rect width='24' height='12' fill='#FCD116' />
      <rect y='12' width='24' height='6' fill='#003893' />
      <rect y='18' width='24' height='6' fill='#CE1126' />
    </>
  ),
  PE: (
    <>
      <rect width='8' height='24' fill='#D91023' />
      <rect x='8' width='8' height='24' fill='#FFFFFF' />
      <rect x='16' width='8' height='24' fill='#D91023' />
    </>
  ),
  CL: (
    <>
      <rect width='24' height='12' fill='#FFFFFF' />
      <rect y='12' width='24' height='12' fill='#D52B1E' />
      <rect width='12' height='12' fill='#0039A6' />
      <polygon points='6,3.3 6.65,5.11 8.57,5.17 7.05,6.34 7.59,8.18 6,7.1 4.41,8.18 4.95,6.34 3.43,5.17 5.35,5.11' fill='#FFFFFF' />
    </>
  ),
  BO: (
    <>
      <rect width='24' height='8' fill='#D52B1E' />
      <rect y='8' width='24' height='8' fill='#F9E300' />
      <rect y='16' width='24' height='8' fill='#007934' />
    </>
  ),
};

interface Props {
  /** Código de moneda (ARS, USD…) o token de belo (ARGt, USDT…). */
  moneda: string | null | undefined;
  tamano?: number;
  className?: string;
}

const Bandera = ({ moneda, tamano = 20, className = "" }: Props) => {
  const id = useId();
  const pais = paisDeMoneda(moneda);
  if (!pais) return null;
  const recorte = `bandera-${id.replace(/:/g, "")}`;
  return (
    <svg className={`bandera ${className}`.trim()} width={tamano} height={tamano} viewBox='0 0 24 24' aria-hidden='true'
         focusable='false'>
      <defs>
        <clipPath id={recorte}><circle cx='12' cy='12' r='12' /></clipPath>
      </defs>
      <g clipPath={`url(#${recorte})`}>{DIBUJOS[pais]}</g>
      <circle className='bandera__borde' cx='12' cy='12' r='11.5' fill='none' strokeWidth='1' />
    </svg>
  );
};

export default Bandera;
