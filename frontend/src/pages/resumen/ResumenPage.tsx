import { Link } from "react-router-dom";
import IngresoExplicado from "../../components/actividad/IngresoExplicado";
import { ESPERAN_A_LA_PERSONA, NOMBRES_CUENTA } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import { cuentaService } from "../../services/cuenta.service";
import { operacionesService } from "../../services/operaciones.service";
import { agruparPorIngreso } from "../../utils/agrupar";
import { formatearMonto } from "../../utils/formato";

const ResumenPage = () => {
  const saldos = useConsulta(cuentaService.saldos, 10000, "No se pudieron leer tus saldos en Belo.");
  const cotizacion = useConsulta(cuentaService.cotizacion, 60000);
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 200), 5000);

  const ops = operaciones.datos ?? [];
  const esperan = ops.filter((o) => ESPERAN_A_LA_PERSONA.includes(o.estado)).length;
  const ultimo = agruparPorIngreso(ops)[0];
  const conSaldo = (saldos.datos ?? []).filter((s) => Number(s.disponible) > 0);
  const c = cotizacion.datos;

  return (
    <div className='pagina'>
      <header className='pagina__encabezado'>
        <h1 className='pagina__titulo'>Tu dinero, dentro de tu mandato.</h1>
        <p className='pagina__bajada' aria-live='polite'>
          {esperan > 0
            ? `${esperan} ${esperan === 1 ? "movimiento espera" : "movimientos esperan"} tu decisión. Lo demás sigue tus reglas.`
            : "Nada espera tu decisión: el agente trabaja dentro de las reglas que fijaste."}
        </p>
        {esperan > 0 && (
          <div className='acciones'>
            <Link to='/aprobaciones' className='boton boton--primario'>Revisar {esperan === 1 ? "el pendiente" : "los pendientes"}</Link>
          </div>
        )}
      </header>

      <section className='seccion' aria-labelledby='titulo-saldos'>
        <h2 id='titulo-saldos' className='seccion__titulo'>Tus saldos en Belo</h2>
        {saldos.error && <p className='aviso aviso--error'>{saldos.error}</p>}
        {saldos.cargando && !saldos.datos && <p className='cargando'>Leyendo tus saldos…</p>}
        {saldos.datos && conSaldo.length === 0 && (
          <div className='vacio'>
            <span className='vacio__titulo'>Tu cuenta todavía no tiene saldo</span>
            <span>Cuando llegue un cobro, el agente lo reparte según tu mandato.</span>
          </div>
        )}
        <div className='rejilla'>
          {conSaldo.map((s) => (
            <article key={s.cuenta} className='tarjeta'>
              <span className='tarjeta__etiqueta'>{NOMBRES_CUENTA[s.moneda] ?? s.moneda}</span>
              <span className='tarjeta__cifra cifra'>{formatearMonto(s.disponible, s.moneda)}</span>
            </article>
          ))}
          {c && (
            <article className='tarjeta'>
              <span className='tarjeta__etiqueta'>Cotización {c.par.replace("-", " → ")}</span>
              <span className='tarjeta__cifra cifra'>{formatearMonto(c.tasa, c.moneda_local)}</span>
              <span className={`en-vivo ${c.fuente === "api" && c.confiable ? "en-vivo--activo" : "en-vivo--respaldo"}`}>
                {c.fuente === "api" && c.confiable ? "Belo, en vivo" : "Respaldo: lo que dependa de ella pide tu aprobación"}
              </span>
            </article>
          )}
        </div>
      </section>

      <section className='seccion' aria-labelledby='titulo-ultimo'>
        <div className='seccion__fila'>
          <h2 id='titulo-ultimo' className='seccion__titulo'>Tu último cobro</h2>
          {ultimo && <Link to='/actividad' className='boton boton--fantasma'>Ver toda la actividad →</Link>}
        </div>
        {ultimo ? (
          <IngresoExplicado ingresoId={ultimo.ingresoId} operaciones={ultimo.operaciones} compacto />
        ) : (
          <div className='vacio'>
            <span className='vacio__titulo'>Todavía no llegó ningún cobro</span>
            <span>Cuando un cliente te pague, verás acá a dónde fue cada peso y por qué.</span>
          </div>
        )}
      </section>
    </div>
  );
};

export default ResumenPage;
