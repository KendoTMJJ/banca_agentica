import { useState } from "react";
import type { CotizacionActivo, Cotizaciones } from "../../interfaces/cuenta/cuenta.interface";
import Bandera from "../shared/Bandera";

/** Cuántas tarjetas se ven antes de "Ver todas" (en celular igual se puede deslizar). */
const VISIBLES = 4;

/** El país de cada stablecoin de belo (para el círculo de la tarjeta). */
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
  // Las monedas de cada país llevan su bandera; los dólares digitales, su "$" de color.
  if (!dolar && PAIS[activo]) {
    return (
      <span className='cotiza__glifo cotiza__glifo--bandera' aria-hidden='true'>
        <Bandera moneda={activo} tamano={38} />
      </span>
    );
  }
  return (
    <span className={`cotiza__glifo ${dolar ? `cotiza__glifo--${activo.toLowerCase()}` : ""}`} aria-hidden='true'>
      {dolar ? "$" : PAIS[activo] ?? activo.slice(0, 2)}
    </span>
  );
};

const Tarjeta = ({ fila, token }: { fila: CotizacionActivo; token: string }) => (
  <li className='cotiza'>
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
  </li>
);

interface Props {
  datos: Cotizaciones | null;
  error: string | null;
  cargando: boolean;
}

/** "Cotizaciones" como en la app de belo: cada activo en la moneda de la cuenta, "Vendes a" y "Compras a". */
const PanelCotizaciones = ({ datos, error, cargando }: Props) => {
  const [todas, setTodas] = useState(false);
  const filas = datos?.cotizaciones ?? [];
  const mostradas = todas ? filas : filas.slice(0, VISIBLES);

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
        {filas.length > VISIBLES && (
          <button type='button' className='cotizaciones__ver' aria-expanded={todas} aria-controls='lista-cotizaciones'
                  onClick={() => setTodas((v) => !v)}>
            {todas ? "Ver menos" : `Ver todas (${filas.length})`}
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

      {filas.length > 0 && (
        <ul id='lista-cotizaciones' className={`cotizaciones__pista ${todas ? "cotizaciones__pista--todas" : ""}`}
            aria-label={`Cotizaciones en ${datos?.token ?? ""}`} tabIndex={0}>
          {mostradas.map((f) => <Tarjeta key={f.activo} fila={f} token={datos?.token ?? ""} />)}
        </ul>
      )}
    </section>
  );
};

export default PanelCotizaciones;
