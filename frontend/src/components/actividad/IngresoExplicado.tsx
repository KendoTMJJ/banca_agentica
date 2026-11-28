import { useCallback, useState } from "react";
import { useConsulta } from "../../hooks/useConsulta";
import type {
  Visual,
  VisualCambios,
  VisualDecision,
  VisualLineaTiempo,
  VisualRango,
  VisualReparto,
} from "../../interfaces/explicacion/explicacion.interface";
import type { Operacion } from "../../interfaces/operacion/operacion.interface";
import { explicacionesService } from "../../services/explicaciones.service";
import CambiosPorCuenta from "../explicacion/CambiosPorCuenta";
import VisualRepartoBar from "../explicacion/VisualRepartoBar";
import MovimientoFila from "./MovimientoFila";

interface Props {
  ingresoId: string;
  operaciones: Operacion[];
  /** Solo el resumen y el reparto (para la pantalla de inicio). */
  compacto?: boolean;
}

function porOperacion<T extends Visual & { operacion_id: string }>(visuales: Visual[], tipo: T["tipo"]) {
  const mapa = new Map<string, T>();
  for (const v of visuales) if (v.tipo === tipo) mapa.set((v as T).operacion_id, v as T);
  return mapa;
}

/** Todo lo que pasó con un cobro: a dónde fue, cada decisión con su porqué y cómo quedaron las cuentas. */
const IngresoExplicado = ({ ingresoId, operaciones, compacto = false }: Props) => {
  const [conIa, setConIa] = useState(false);
  const pedir = useCallback(() => explicacionesService.deIngreso(ingresoId, conIa), [ingresoId, conIa]);
  const { datos, error, cargando } = useConsulta(pedir, compacto ? undefined : 10000, "No se pudo cargar la explicación.");

  if (cargando && !datos) return <div className='tarjeta'><p className='cargando'>Armando la explicación…</p></div>;
  if (!datos) return <div className='tarjeta'><p className='aviso aviso--error'>{error}</p></div>;

  const reparto = datos.visuales.find((v): v is VisualReparto => v.tipo === "reparto");
  const cambios = datos.visuales.find((v): v is VisualCambios => v.tipo === "cambios_por_cuenta");
  const decisiones = porOperacion<VisualDecision>(datos.visuales, "decision");
  const rangos = porOperacion<VisualRango>(datos.visuales, "rango");
  const lineas = porOperacion<VisualLineaTiempo>(datos.visuales, "linea_tiempo");
  const ordenadas = [...operaciones].sort((a, b) => a.creado_en.localeCompare(b.creado_en));

  return (
    <section className='tarjeta ingreso' aria-label={datos.titulo}>
      <header className='ingreso__cabecera'>
        <h3 className='ingreso__titulo'>{datos.titulo}</h3>
        {!compacto && (
          <button type='button' className='boton boton--fantasma ingreso__ia' onClick={() => setConIa((v) => !v)}
                  aria-pressed={conIa}>
            {conIa ? (datos.fuente_frases === "ia" ? "Redactado con IA" : "Redactando con IA…") : "Redactar con IA"}
          </button>
        )}
      </header>
      <p className='voz'>{datos.resumen}</p>
      {reparto && <VisualRepartoBar visual={reparto} />}

      {!compacto && (
        <>
          <div className='ingreso__movimientos'>
            {ordenadas.map((op) => (
              <MovimientoFila key={op.id} op={op} frase={datos.frases[op.id]}
                              decision={decisiones.get(op.id)} rango={rangos.get(op.id)} linea={lineas.get(op.id)} />
            ))}
          </div>
          {cambios && (
            <div className='ingreso__cambios'>
              <h4 className='seccion__titulo'>Cómo quedaron tus cuentas</h4>
              <CambiosPorCuenta visual={cambios} />
            </div>
          )}
        </>
      )}
    </section>
  );
};

export default IngresoExplicado;
