import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { ESPERAN_A_LA_PERSONA } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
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
  { a: "/mandato", texto: "Tus reglas", icono: <Icono><path d='M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z' /><path d='M9 12l2 2 4-4' /></Icono> },
];

type Conexion = { texto: string; clase: string };

const Navbar = () => {
  // Lo que necesita a la persona: aprobar, confirmar en belo o mover a la alcancía.
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 200), 5000);
  const cotizacion = useConsulta(cuentaService.cotizacion, 60000);
  // La propuesta de reparto del sobrante también espera a la persona.
  const repartos = useConsulta(flujosService.repartosPendientes, 10000);
  const cuantas = (operaciones.datos ?? []).filter((o) => ESPERAN_A_LA_PERSONA.includes(o.estado)).length
    + (repartos.datos?.length ?? 0);

  // La cotización llega de belo en vivo (fuente "api") o de un respaldo cuando belo no responde.
  const c = cotizacion.datos;
  const conexion: Conexion =
    cotizacion.error ? { texto: "Sin conexión con el servidor", clase: "conexion--espera" }
    : !c ? { texto: "Conectando con belo…", clase: "conexion--neutra" }
    : c.fuente === "api" && c.confiable ? { texto: "Conectado a belo", clase: "conexion--ok" }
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

        <span className={`conexion ${conexion.clase}`} role='status'>{conexion.texto}</span>
      </header>
    </div>
  );
};

export default Navbar;
