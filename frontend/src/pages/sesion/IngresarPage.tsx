import { useState } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { useConsulta } from "../../hooks/useConsulta";
import { iniciarLogin } from "../../services/auth/belo-oauth";
import { haySesion } from "../../services/auth/sesion";
import { cuentaService } from "../../services/cuenta.service";

/** Solo rutas internas: un ?volver=https://otro.sitio no puede sacar a la persona de la app. */
const destinoSeguro = (volver: string | null): string =>
  volver && volver.startsWith("/") && !volver.startsWith("//") ? volver : "/";

/**
 * Iniciar sesión con Belo. El login lo hace la persona en Belo (OAuth + PKCE): la app nunca ve su
 * contraseña. Al volver, BIA queda autorizado a actuar por ella dentro de sus reglas.
 */
const IngresarPage = () => {
  const [parametros] = useSearchParams();
  const volver = destinoSeguro(parametros.get("volver"));
  const salud = useConsulta(cuentaService.salud, undefined, "No se pudo conectar con el servidor.");
  const [yendo, setYendo] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (salud.datos?.auth_modo === "demo" || haySesion()) return <Navigate to={volver} replace />;

  const ingresar = async () => {
    const { belo_auth_url: authUrl, belo_recurso: recurso } = salud.datos ?? {};
    if (!authUrl || !recurso) return;
    setYendo(true);
    setError(null);
    try {
      await iniciarLogin({ authUrl, recurso }, volver);      // sale de la app hacia Belo
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo iniciar sesión con Belo.");
      setYendo(false);
    }
  };

  return (
    <div className='root-layout'>
      <main id='contenido' className='root-layout__main'>
        <div className='pagina'>
          <section className='panel-marca aviso-pagina' aria-labelledby='titulo-ingresar'>
            <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
              <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
            </svg>
            <span className='etiqueta'>Banca agéntica</span>
            <h1 id='titulo-ingresar' className='cobro__titulo'>Inicia sesión con tu cuenta de belo</h1>
            <p className='cobro__bajada'>
              Entras en belo y autorizas a BIA a actuar por ti, siempre dentro de tus reglas: lo que se salga
              de ellas espera tu aprobación, y mover dinero en belo te pide confirmarlo con un código.
            </p>
            {(error || salud.error) && <p className='aviso' role='alert'>{error ?? salud.error}</p>}
            <div className='acciones acciones--apiladas'>
              <button type='button' className='boton boton--primario' onClick={ingresar}
                      disabled={yendo || !salud.datos?.belo_auth_url}>
                {yendo ? "Abriendo belo…" : "Iniciar sesión con belo"}
              </button>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
};

export default IngresarPage;
