import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { completarLogin } from "../../services/auth/belo-oauth";
import { abrirSesion } from "../../services/auth/sesion";

/**
 * Un código de Belo se canjea UNA vez. En desarrollo React monta dos veces (StrictMode): sin esto el
 * segundo canje fallaría. La promesa queda guardada por URL y ambos montajes esperan la misma.
 */
const enCurso = new Map<string, Promise<string>>();

const terminar = (busqueda: string): Promise<string> => {
  let promesa = enCurso.get(busqueda);
  if (!promesa) {
    promesa = (async () => {
      const { tokens, clientId, volver } = await completarLogin(new URLSearchParams(busqueda));
      await abrirSesion(tokens, clientId);        // los tokens de Belo van al backend y se descartan aquí
      return volver;
    })();
    enCurso.set(busqueda, promesa);
  }
  return promesa;
};

/** /auth/callback: Belo vuelve aquí después del login. */
const CallbackPage = () => {
  const navegar = useNavigate();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let vigente = true;
    terminar(window.location.search)
      .then((volver) => {
        if (vigente) navegar(volver.startsWith("/") && !volver.startsWith("//") ? volver : "/", { replace: true });
      })
      .catch((e: unknown) => {
        if (vigente) setError(e instanceof Error ? e.message : "No se pudo completar el inicio de sesión.");
      });
    return () => { vigente = false; };
  }, [navegar]);

  return (
    <div className='root-layout'>
      <main id='contenido' className='root-layout__main'>
        <div className='pagina'>
          <section className='panel-marca aviso-pagina' aria-labelledby='titulo-callback' aria-live='polite'>
            {error ? (
              <>
                <span className='etiqueta etiqueta--espera'>No se pudo iniciar sesión</span>
                <h1 id='titulo-callback' className='cobro__titulo'>Algo salió mal con belo</h1>
                <p className='cobro__bajada'>{error}</p>
                <div className='acciones acciones--apiladas'>
                  <Link to='/ingresar' className='boton boton--primario' replace>Intentar de nuevo</Link>
                </div>
              </>
            ) : (
              <>
                <span className='etiqueta'>belo</span>
                <h1 id='titulo-callback' className='cobro__titulo'>Conectando tu cuenta…</h1>
                <p className='cobro__bajada'>Estamos abriendo tu sesión con lo que autorizaste en belo.</p>
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
};

export default CallbackPage;
