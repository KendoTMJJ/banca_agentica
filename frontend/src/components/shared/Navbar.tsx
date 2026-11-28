import { NavLink } from "react-router-dom";
import { useConsulta } from "../../hooks/useConsulta";
import { cuentaService } from "../../services/cuenta.service";
import { operacionesService } from "../../services/operaciones.service";
import { formatearMonto } from "../../utils/formato";

const ENLACES = [
  { a: "/", texto: "Resumen" },
  { a: "/aprobaciones", texto: "Aprobaciones" },
  { a: "/actividad", texto: "Actividad" },
  { a: "/mandato", texto: "Mandato" },
];

const Navbar = () => {
  const pendientes = useConsulta(() => operacionesService.listar("requiere_aprobacion"), 5000);
  const cotizacion = useConsulta(cuentaService.cotizacion, 60000);
  const cuantas = pendientes.datos?.length ?? 0;
  const c = cotizacion.datos;
  const enVivo = c?.fuente === "api" && c.confiable;

  return (
    <header className='navbar'>
      <div className='navbar__contenido'>
        <NavLink to='/' className='navbar__marca' aria-label='Banca agéntica, inicio'>
          <span className='navbar__sello' aria-hidden='true'>§</span>
          Banca agéntica
        </NavLink>

        <nav className='navbar__enlaces' aria-label='Secciones'>
          {ENLACES.map((e) => (
            <NavLink key={e.a} to={e.a} end={e.a === "/"} className='navbar__enlace'>
              {e.texto}
              {e.a === "/aprobaciones" && cuantas > 0 && (
                <span className='navbar__contador' aria-label={`${cuantas} pendientes`}>{cuantas}</span>
              )}
            </NavLink>
          ))}
        </nav>

        <div className='navbar__estado'>
          {c && (
            <span className={`en-vivo ${enVivo ? "en-vivo--activo" : "en-vivo--respaldo"}`}
                  title={enVivo ? "Cotización de Belo, en vivo" : "Cotización de respaldo: lo que dependa de ella pide tu aprobación"}>
              <span className='cifra'>USD → {formatearMonto(c.tasa, c.moneda_local)}</span>
            </span>
          )}
          <NavLink to='/demo' className='boton boton--contorno navbar__demo'>Demo</NavLink>
        </div>
      </div>
    </header>
  );
};

export default Navbar;
