import { Link } from "react-router-dom";
import TarjetaAprobacion from "../../components/aprobaciones/TarjetaAprobacion";
import { ESPERAN_A_LA_PERSONA, TIPOS } from "../../constants/estados";
import { useConsulta } from "../../hooks/useConsulta";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import type { DestinoPago, Reglas } from "../../interfaces/reglas/reglas.interface";
import { cuentaService } from "../../services/cuenta.service";
import { operacionesService } from "../../services/operaciones.service";
import { reglasService } from "../../services/reglas.service";
import { formatearMonto, nombreDestino } from "../../utils/formato";

const CANTIDAD = ["Nada", "Una cosa", "Dos cosas", "Tres cosas", "Cuatro cosas", "Cinco cosas",
  "Seis cosas", "Siete cosas", "Ocho cosas", "Nueve cosas", "Diez cosas"];

/** "Tres cosas esperan por ti" / "Una cosa espera por ti" / "Nada espera por ti". */
function tituloPendientes(n: number): string {
  const cuantas = CANTIDAD[n] ?? `${n} cosas`;
  return `${cuantas} ${n === 1 || n === 0 ? "espera" : "esperan"} por ti`;
}

/** El alias (o CBU, mail…) del gasto fijo al que va un pago "comercio:<nombre>". */
function destinoDelPago(op: Operacion, reglas: Reglas | null): DestinoPago | null {
  if (op.tipo !== "pago" || !op.destino.startsWith("comercio:")) return null;
  const nombre = op.destino.slice("comercio:".length);
  return reglas?.pagos.gastos_fijos.find((g) => g.comercio === nombre)?.destino ?? null;
}

/** "hoy", "ayer", "el lunes" o "el 12 nov.". */
function cuando(fecha: string): string {
  const d = new Date(fecha);
  if (Number.isNaN(d.getTime())) return "";
  const dias = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(fecha).setHours(0, 0, 0, 0)) / 86400000);
  if (dias <= 0) return "hoy";
  if (dias === 1) return "ayer";
  if (dias < 7) return `el ${new Intl.DateTimeFormat("es-AR", { weekday: "long" }).format(d)}`;
  return `el ${new Intl.DateTimeFormat("es-AR", { day: "numeric", month: "short" }).format(d)}`;
}

const AprobacionesPage = () => {
  // Una sola consulta y se filtra aquí: también funciona con un backend que aún no tenga los estados nuevos.
  const operaciones = useConsulta(() => operacionesService.listar(undefined, 300), 5000,
    "No se pudieron cargar tus pendientes.");
  const reglas = useConsulta(reglasService.obtener);
  const cotizacion = useConsulta(cuentaService.cotizacion, 60000);

  const todas = operaciones.datos ?? [];
  const porAprobar = todas.filter((o) => o.estado === "requiere_aprobacion");
  const enBelo = todas
    .filter((o) => o.estado === "esperando_persona" || o.estado === "esperando_confirmacion")
    .sort((a, b) => (a.estado === b.estado ? 0 : a.estado === "esperando_persona" ? -1 : 1));
  const total = todas.filter((o) => ESPERAN_A_LA_PERSONA.includes(o.estado)).length;
  // Lo que la persona ya decidió: el motor lo retuvo y ella aprobó o rechazó.
  const decididas = todas
    .filter((o) => o.decision === "requiere_aprobacion" && o.estado !== "requiere_aprobacion" && o.decidido_en)
    .sort((a, b) => (b.decidido_en ?? "").localeCompare(a.decidido_en ?? ""))
    .slice(0, 5);

  const props = (op: Operacion) => ({
    op,
    alDecidir: () => void operaciones.recargar(),
    destinoPago: destinoDelPago(op, reglas.datos),
    cotizacion: cotizacion.datos,
  });

  return (
    <div className='pagina aprobaciones'>
      {/* Celular: volver y la posición, como aprobar-movil.dc.html */}
      <div className='aprobaciones__movil solo-movil'>
        <Link to='/' className='volver' aria-label='Volver al resumen'>
          <svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.4' aria-hidden='true'>
            <path d='M15 5l-7 7 7 7' />
          </svg>
        </Link>
        <span className='aprobaciones__posicion'>{total > 0 ? `1 de ${total} ${total === 1 ? "pendiente" : "pendientes"}` : "Sin pendientes"}</span>
        <span className='aprobaciones__hueco' aria-hidden='true' />
      </div>

      <header className='encabezado'>
        <h1 className='encabezado__titulo'>{operaciones.datos ? tituloPendientes(total) : "Lo que espera por ti"}</h1>
        <p className='encabezado__bajada'>
          El agente no mueve tu plata sin permiso cuando algo se sale de tus reglas. Y lo que belo no le deja hacer, te lo deja listo para que lo hagas tú.
        </p>
      </header>

      {operaciones.error && <p className='aviso aviso--error'>{operaciones.error}</p>}
      {operaciones.cargando && !operaciones.datos && <div className='panel-marca esqueleto esqueleto--alto' aria-label='Buscando pendientes…' />}

      <div className='aprobaciones__bandeja' aria-live='polite'>
        {operaciones.datos && total === 0 && (
          <div className='panel aprobaciones__vacio'>
            <span className='etiqueta'>Todo al día</span>
            <h2 className='titulo-panel'>No tienes nada para aprobar</h2>
            <p className='tarea__texto'>Cuando algo se salga de tus reglas, el agente te lo va a preguntar aquí.</p>
          </div>
        )}

        {porAprobar.map((op) => <TarjetaAprobacion key={op.id} {...props(op)} />)}

        {enBelo.length > 0 && (
          <div className='aprobaciones__rejilla'>
            {enBelo.map((op) => <TarjetaAprobacion key={op.id} {...props(op)} />)}
          </div>
        )}
      </div>

      {decididas.length > 0 && (
        <section className='decididas' aria-labelledby='titulo-decididas'>
          <h2 id='titulo-decididas' className='decididas__titulo'>Ya decidiste</h2>
          <ul className='decididas__lista'>
            {decididas.map((op) => {
              const rechazada = op.estado === "rechazada";
              return (
                <li key={op.id} className='decididas__fila'>
                  <span>
                    {TIPOS[op.tipo]}{op.tipo === "pago" ? ` a ${nombreDestino(op.destino)}` : ""},{" "}
                    <span className='cifra'>{formatearMonto(op.monto, op.moneda)}</span>
                  </span>
                  <span className={rechazada ? "decididas__rechazada" : "decididas__aprobada"}>
                    {rechazada ? "Rechazaste" : "Aprobaste"} {cuando(op.decidido_en ?? "")}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
};

export default AprobacionesPage;
