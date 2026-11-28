import { Link } from "react-router-dom";

const NotFoundPage = () => (
  <div className='pagina'>
    <header className='pagina__encabezado'>
      <h1 className='pagina__titulo'>Esta página no existe.</h1>
      <p className='pagina__bajada'>Vuelve al resumen para ver tu dinero y lo que espera tu decisión.</p>
      <div className='acciones'>
        <Link to='/' className='boton boton--primario'>Ir al resumen</Link>
      </div>
    </header>
  </div>
);

export default NotFoundPage;
