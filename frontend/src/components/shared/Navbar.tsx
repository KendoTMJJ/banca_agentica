import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { ESPERAN_A_LA_PERSONA } from "../../constants/estados";
import { formatearMonto } from "../../utils/formato";
import { useConsulta } from "../../hooks/useConsulta";
import { cerrarSesion, persona } from "../../services/auth/sesion";
import { cuentaService } from "../../services/cuenta.service";
import { flujosService } from "../../services/flujos.service";
import { operacionesService } from "../../services/operaciones.service";
import Marca from "./Marca";

/* Íconos de la barra inferior en el celular (las maquetas no muestran el menú a 390px) */
const Icono = ({ children }: { children: ReactNode }) => (
  <svg className='navbar__icono' width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor'
       strokeWidth='2' strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
    {children}
  </svg>
);

const ENLACES = [
  { a: "/", texto: "Resumen", icono: <Icono><path d='M3 12h4l3-8 4 16 3-8h4' /></Icono> },
  { a: "/aprobaciones", texto: "Aprobaciones", icono: <Icono><path d='M4 13l3-8h10l3 8v6H4z' /><path d='M4 13h5l1 2h4l1-2h5' /></Icono> },
  { a: "/actividad", texto: "Actividad", icono: <Icono><path d='M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01' /></Icono> },
  { a: "/facturas", texto: "Facturas", icono: <Icono><path d='M7 3h7l4 4v14H7z' /><path d='M14 3v4h4M10 12h5M10 16h5' /></Icono> },
  { a: "/mandato", texto: "Reglas de BIA", icono: <Icono><path d='M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z' /><path d='M9 12l2 2 4-4' /></Icono> },
];

type Conexion = { texto: string; clase: string; tasa?: string };

const Navbar = () => {
  // Lo que necesita a la persona: aprobar, confirmar en belo o mover a la alcancía.
  // Para el contador alcanza con cada 10 s: la página abierta ya refresca más seguido.
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 200), 10000);
  const cotizaciones = useConsulta(() => cuentaService.cotizaciones(), 60000);
  // La propuesta de reparto del sobrante también espera a la persona.
  const repartos = useConsulta(flujosService.repartosPendientes, 10000);
  const salud = useConsulta(cuentaService.salud, 30000);
  const quien = persona();
  // Cierra la sesión de ESTE dispositivo (el celular sigue con la suya) y vuelve a la pantalla de ingreso.
  const salir = async () => {
    await cerrarSesion();
    window.location.assign("/ingresar");
  };
  const cuantas = (operaciones.datos ?? []).filter((o) => ESPERAN_A_LA_PERSONA.includes(o.estado)).length
    + (repartos.datos?.length ?? 0);

  // "belo real" o "Simulador de belo" (GET /salud) y lo que vale 1 USD en la moneda de la cuenta
  // (lo que paga belo al vender USDT, como en su app). Si es de respaldo, belo no está respondiendo.
  const c = cotizaciones.datos;
  const dolar = c?.cotizaciones.find((f) => f.activo === "USDT")?.vendes;
  const modo = salud.datos?.belo_modo === "mcp" ? "belo real" : salud.datos?.belo_modo === "simulado" ? "Simulador de belo" : "belo";
  const conexion: Conexion =
    cotizaciones.error && salud.error ? { texto: "Sin conexión con el servidor", clase: "conexion--espera" }
    : !c ? { texto: "Conectando con belo…", clase: "conexion--neutra" }
    : c.fuente === "api"
      ? { texto: modo, tasa: dolar ? `· 1 USD = ${formatearMonto(dolar, c.moneda_local)}` : undefined, clase: "conexion--ok" }
      : { texto: "belo no responde", clase: "conexion--espera" };

  return (
    <div className='navbar'>
      <header className='navbar__barra'>
        <NavLink to='/' className='navbar__marca' aria-label='Banca agéntica, inicio'>
          <Marca />
          <span className='navbar__nombre'>Banca agéntica</span>
        </NavLink>

        <nav className='navbar__enlaces' aria-label='Secciones'>
          {ENLACES.map((e) => (
            <NavLink key={e.a} to={e.a} end={e.a === "/"} className='navbar__enlace'>
              <span className='navbar__icono-caja'>
                {e.icono}
                {e.a === "/aprobaciones" && cuantas > 0 && (
                  <span className='navbar__contador' aria-hidden='true'>{cuantas}</span>
                )}
              </span>
              <span className='navbar__texto'>{e.texto}</span>
              {e.a === "/aprobaciones" && cuantas > 0 && <span className='sr-only'>, {cuantas} pendientes</span>}
            </NavLink>
          ))}
        </nav>

        <span className={`conexion ${conexion.clase}`} role='status'>
          {conexion.texto}
          {conexion.tasa && <span className='conexion__tasa cifra'>{conexion.tasa}</span>}
        </span>

        {salud.datos?.auth_modo === "belo" && (
          <button type='button' className='navbar__salir' onClick={salir}
                  title={quien?.email ? `Cerrar sesión de ${quien.email}` : "Cerrar sesión"}>
            <Icono><path d='M15 4h4v16h-4' /><path d='M10 8l-4 4 4 4' /><path d='M6 12h10' /></Icono>
            <span className='navbar__texto'>Salir</span>
          </button>
        )}
      </header>
    </div>
  );
};

export default Navbar;
