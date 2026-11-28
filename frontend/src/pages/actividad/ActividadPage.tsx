import { useCallback } from "react";
import IngresoExplicado from "../../components/actividad/IngresoExplicado";
import MovimientoFila from "../../components/actividad/MovimientoFila";
import PreguntaAgente from "../../components/actividad/PreguntaAgente";
import { useConsulta } from "../../hooks/useConsulta";
import type { VisualDecision } from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import type { DestinoPago } from "../../interfaces/reglas/reglas.interface";
import { cuentaService } from "../../services/cuenta.service";
import { explicacionesService } from "../../services/explicaciones.service";
import { operacionesService } from "../../services/operaciones.service";
import { reglasService } from "../../services/reglas.service";
import { agruparPorIngreso } from "../../utils/agrupar";
import { formatearFecha } from "../../utils/formato";
import { linkDeBelo } from "../../utils/resultado";

const TITULO_RIESGO: Partial<Record<Operacion["estado"], string>> = {
  ejecutada: "Congelé tu tarjeta",
  requiere_aprobacion: "Quiero congelar tu tarjeta",
  esperando_confirmacion: "Congelar tu tarjeta: confírmalo en belo",
};

/** Alerta de riesgo: el agente de riesgo congeló (o quiere congelar) la tarjeta. Panel rojo, arriba. */
const AlertaRiesgo = ({ op }: { op: Operacion }) => {
  const link = linkDeBelo(op);
  return (
    <section className='alerta-riesgo' aria-live='polite' aria-labelledby='titulo-riesgo'>
      <span className='alerta-riesgo__icono'>
        <svg width='40' height='40' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
             strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
          <path d='M12 4l9 16H3z' /><path d='M12 10v4M12 17v.5' />
        </svg>
      </span>
      <div className='alerta-riesgo__texto'>
        <strong id='titulo-riesgo' className='alerta-riesgo__titulo'>{TITULO_RIESGO[op.estado] ?? "Revisé un cobro de tu tarjeta"}</strong>
        <p className='alerta-riesgo__cuerpo'>
          {op.explicacion ?? op.motivo} {op.estado === "ejecutada" && "Para descongelarla, entra a belo."} {formatearFecha(op.creado_en)}.
        </p>
      </div>
      {/* TODO: la API no da un link a la app de belo para la tarjeta; el botón aparece solo si viene resultado.link. */}
      {link && <a className='boton boton--contorno' href={link} target='_blank' rel='noopener noreferrer'>Abrir belo</a>}
    </section>
  );
};

/** Un pago de factura con su frase y su regla (GET /explicaciones/operacion/{id}). */
const PagoDeFactura = ({ op, destino }: { op: Operacion; destino: DestinoPago | null | undefined }) => {
  const pedir = useCallback(() => explicacionesService.deOperacion(op.id), [op.id]);
  const { datos } = useConsulta(pedir, 15000);
  const decision = datos?.visuales.find((v): v is VisualDecision => v.tipo === "decision");
  return <MovimientoFila op={op} frase={datos?.frases[op.id]} decision={decision} destinoPago={destino} />;
};

/** Prefijo del thread_id de los pagos que nacen de una factura (agentes/facturas.py). */
const HILO_FACTURA = "factura_";

const ActividadPage = () => {
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 300), 5000, "No se pudo cargar la actividad.");
  const alcancias = useConsulta(cuentaService.alcancias, 60000);
  const reglas = useConsulta(reglasService.obtener);

  const ops = operaciones.datos ?? [];
  const grupos = agruparPorIngreso(ops);
  // Los pagos de facturas no pertenecen a un cobro: van en su propio grupo, el más reciente arriba.
  const deFacturas = ops.filter((o) => o.thread_id.startsWith(HILO_FACTURA)).sort((a, b) => b.creado_en.localeCompare(a.creado_en));
  const riesgo = [...ops].filter((o) => o.tipo === "congelar_tarjeta").sort((a, b) => b.creado_en.localeCompare(a.creado_en))[0];
  const destinos: Record<string, DestinoPago | null | undefined> = Object.fromEntries(
    (reglas.datos?.pagos.gastos_fijos ?? []).map((g) => [`comercio:${g.comercio}`, g.destino]),
  );

  return (
    <div className='pagina actividad'>
      <header className='encabezado'>
        <h1 className='encabezado__titulo'>Todo lo que hizo el agente</h1>
        <p className='encabezado__bajada'>Cada movimiento, con su razón y la regla que siguió.</p>
      </header>

      <PreguntaAgente />

      {riesgo && <AlertaRiesgo op={riesgo} />}

      <div className='actividad__feed' aria-live='polite' aria-label='Cobros recientes'>
        {operaciones.error && <p className='aviso aviso--error'>{operaciones.error}</p>}
        {operaciones.cargando && !operaciones.datos && <div className='panel esqueleto esqueleto--alto' aria-label='Cargando actividad…' />}
        {operaciones.datos && grupos.length === 0 && deFacturas.length === 0 && (
          <div className='panel'>
            <span className='etiqueta'>Todavía nada</span>
            <p className='tarea__texto'>Cuando llegue un cobro, aparecerá acá con la explicación de cada movimiento.</p>
          </div>
        )}
        {deFacturas.length > 0 && (
          <section className='panel cobro-feed' aria-label='Pagos de facturas'>
            <h2 className='cobro-feed__titulo'>Pagos de facturas</h2>
            {deFacturas.map((op) => <PagoDeFactura key={op.id} op={op} destino={destinos[op.destino]} />)}
          </section>
        )}
        {grupos.map((g) => (
          <IngresoExplicado key={g.ingresoId} ingresoId={g.ingresoId} operaciones={g.operaciones}
                            alcancias={alcancias.datos ?? []} destinos={destinos} />
        ))}
      </div>
    </div>
  );
};

export default ActividadPage;
