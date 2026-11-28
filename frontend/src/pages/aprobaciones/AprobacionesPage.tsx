import TarjetaAprobacion from "../../components/aprobaciones/TarjetaAprobacion";
import EstadoBadge from "../../components/shared/EstadoBadge";
import { TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import { operacionesService } from "../../services/operaciones.service";
import { formatearMonto, formatearHora } from "../../utils/formato";

/** Solo se abre un link de Belo si es https: viene de la API, pero se valida igual. */
function linkSeguro(valor: unknown): string | null {
  return typeof valor === "string" && valor.startsWith("https://") ? valor : null;
}

const PendienteEnBelo = ({ op }: { op: Operacion }) => {
  const r = op.resultado ?? {};
  const link = linkSeguro(r.link);
  const paso = (r.instruccion ?? {}) as { texto?: unknown };
  const instruccion = typeof paso.texto === "string" ? paso.texto : null;
  return (
    <article className='tarjeta pendiente'>
      <div className='pendiente__fila'>
        <div>
          <span className='aprobacion__tipo'>{TIPOS[op.tipo]}</span>
          <p className='pendiente__monto cifra'>{formatearMonto(op.monto, op.moneda)}</p>
        </div>
        <EstadoBadge estado={op.estado} />
      </div>
      {op.estado === "esperando_persona" ? (
        <p className='voz voz--chica'>{instruccion ?? "Mueve este monto a tu alcancía desde la app de Belo; lo verifico solo."}</p>
      ) : (
        <p className='voz voz--chica'>Belo te pidió confirmarlo en su app{link ? " o en este link" : ""}. Sin tu confirmación no se mueve nada.</p>
      )}
      <div className='acciones'>
        {link && <a className='boton boton--primario' href={link} target='_blank' rel='noopener noreferrer'>Confirmar en Belo</a>}
        {typeof r.vence_aprobacion === "string" && <span className='campo__ayuda'>Vence a las {formatearHora(r.vence_aprobacion)}</span>}
      </div>
    </article>
  );
};

const AprobacionesPage = () => {
  // Una sola consulta y se filtra aquí: también funciona con un backend que aún no tenga los estados nuevos.
  const porAprobar = useConsulta(() => operacionesService.listar(undefined, 300), 5000,
    "No se pudieron cargar tus pendientes.");
  const todas = porAprobar.datos ?? [];
  const lista = todas.filter((o) => o.estado === "requiere_aprobacion");
  const belo = todas.filter((o) => o.estado === "esperando_confirmacion" || o.estado === "esperando_persona");

  return (
    <div className='pagina'>
      <header className='pagina__encabezado'>
        <h1 className='pagina__titulo'>Lo que espera tu decisión.</h1>
        <p className='pagina__bajada'>
          El agente solo te pregunta lo que se sale de tu mandato. Cada pedido trae la regla que lo retuvo y su razón.
        </p>
      </header>

      <section className='seccion' aria-labelledby='titulo-aprobar' aria-live='polite'>
        <h2 id='titulo-aprobar' className='seccion__titulo'>Para aprobar</h2>
        {porAprobar.error && <p className='aviso aviso--error'>{porAprobar.error}</p>}
        {porAprobar.cargando && !porAprobar.datos && <p className='cargando'>Buscando pendientes…</p>}
        {porAprobar.datos && lista.length === 0 && (
          <div className='vacio'>
            <span className='vacio__titulo'>No tienes nada para aprobar</span>
            <span>Cuando algo se salga de tu mandato, el agente te lo va a preguntar aquí.</span>
          </div>
        )}
        <div className='lista-aprobaciones'>
          {lista.map((op) => <TarjetaAprobacion key={op.id} op={op} alDecidir={() => void porAprobar.recargar()} />)}
        </div>
      </section>

      {belo.length > 0 && (
        <section className='seccion' aria-labelledby='titulo-belo' aria-live='polite'>
          <h2 id='titulo-belo' className='seccion__titulo'>Para confirmar en Belo</h2>
          <div className='rejilla'>
            {belo.map((op) => <PendienteEnBelo key={op.id} op={op} />)}
          </div>
        </section>
      )}
    </div>
  );
};

export default AprobacionesPage;
