import { Link } from "react-router-dom";

const NotFoundPage = () => (
  <div className='pagina'>
    <section className='panel-marca aviso-pagina' aria-labelledby='titulo-404'>
      <svg className='sonrisa' width='34' height='14' viewBox='0 0 34 14' fill='none' aria-hidden='true'>
        <path d='M3 3c3.6 5.6 8.2 8 14 8s10.4-2.4 14-8' stroke='currentColor' strokeWidth='4' strokeLinecap='round' />
      </svg>
      <span className='etiqueta'>Error 404</span>
      <h1 id='titulo-404' className='cobro__titulo'>Esta página no existe</h1>
      <p className='cobro__bajada'>Vuelve al resumen para ver tu dinero y lo que espera tu decisión.</p>
      <div className='acciones acciones--apiladas'>
        <Link to='/' className='boton boton--primario'>Ir al resumen</Link>
        <Link to='/actividad' className='boton boton--negro'>Ver la actividad</Link>
      </div>
    </section>
  </div>
);

export default NotFoundPage;
