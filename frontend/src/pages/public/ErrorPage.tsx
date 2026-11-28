import { Link, useRouteError } from "react-router-dom";

/**
 * Red de seguridad del router: si una pantalla falla al dibujarse, la persona ve un mensaje
 * tranquilo, nunca un volcado técnico. Ningún dinero se mueve desde el front.
 */
const ErrorPage = () => {
  const error = useRouteError();
  if (import.meta.env.DEV) console.error(error);

  return (
    <div className='root-layout'>
      <main className='root-layout__main'>
        <div className='pagina'>
          <header className='pagina__encabezado'>
            <h1 className='pagina__titulo'>Esta pantalla tuvo un problema.</h1>
            <p className='pagina__bajada'>
              Tu dinero no se movió por esto: el agente y tu mandato siguen funcionando en el servidor.
              Vuelve a cargar para intentarlo de nuevo.
            </p>
            <div className='acciones'>
              <button type='button' className='boton boton--primario' onClick={() => window.location.reload()}>Volver a cargar</button>
              <Link to='/' className='boton boton--fantasma' reloadDocument>Ir al resumen →</Link>
            </div>
          </header>
        </div>
      </main>
    </div>
  );
};

export default ErrorPage;
