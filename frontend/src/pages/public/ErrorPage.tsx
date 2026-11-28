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
          <section className='panel-marca aviso-pagina' aria-labelledby='titulo-error'>
            <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
              <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
            </svg>
            <span className='etiqueta etiqueta--espera'>Algo no se pudo mostrar</span>
            <h1 id='titulo-error' className='cobro__titulo'>Esta pantalla tuvo un problema</h1>
            <p className='cobro__bajada'>
              Tu dinero no se movió por esto: el agente y tu mandato siguen funcionando en el servidor.
              Vuelve a cargar para intentarlo de nuevo.
            </p>
            <div className='acciones acciones--apiladas'>
              <button type='button' className='boton boton--primario' onClick={() => window.location.reload()}>Volver a cargar</button>
              <Link to='/' className='boton boton--negro' reloadDocument>Ir al resumen</Link>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
};

export default ErrorPage;
