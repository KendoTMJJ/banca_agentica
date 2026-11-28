import IngresoExplicado from "../../components/actividad/IngresoExplicado";
import { useConsulta } from "../../hooks/useConsulta";
import { operacionesService } from "../../services/operaciones.service";
import { agruparPorIngreso } from "../../utils/agrupar";

const ActividadPage = () => {
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 300), 5000,
    "No se pudo cargar la actividad.");
  const grupos = agruparPorIngreso(operaciones.datos ?? []);

  return (
    <div className='pagina'>
      <header className='pagina__encabezado'>
        <h1 className='pagina__titulo'>Cada movimiento, con su porqué.</h1>
        <p className='pagina__bajada'>
          Por cada cobro: a dónde fue el dinero, qué regla decidió cada paso y quién lo aprobó.
        </p>
      </header>

      <section className='seccion' aria-live='polite' aria-label='Cobros recientes'>
        {operaciones.error && <p className='aviso aviso--error'>{operaciones.error}</p>}
        {operaciones.cargando && !operaciones.datos && <p className='cargando'>Cargando actividad…</p>}
        {operaciones.datos && grupos.length === 0 && (
          <div className='vacio'>
            <span className='vacio__titulo'>Todavía no hay actividad</span>
            <span>Cuando llegue un cobro, aparecerá acá con la explicación de cada movimiento.</span>
          </div>
        )}
        {grupos.map((g) => <IngresoExplicado key={g.ingresoId} ingresoId={g.ingresoId} operaciones={g.operaciones} />)}
      </section>
    </div>
  );
};

export default ActividadPage;
