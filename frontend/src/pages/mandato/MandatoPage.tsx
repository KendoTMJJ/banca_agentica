import { useState } from "react";
import { BloqueBolsillos } from "../../components/mandato/Bolsillos";
import { BloqueCobro, BloqueGastos, BloqueLimites, PanelEnPalabras } from "../../components/mandato/BloquesMandato";
import SimulacionMandato from "../../components/mandato/SimulacionMandato";
import { useConsulta } from "../../hooks/useConsulta";
import type { Alcancia } from "../../interfaces/cuenta/cuenta.interface";
import type { Reglas } from "../../interfaces/reglas/reglas.interface";
import { cuentaService } from "../../services/cuenta.service";
import { inteligenciaService } from "../../services/inteligencia.service";
import { reglasService } from "../../services/reglas.service";
import { getErrorMessage } from "../../utils/getErrorMessage";
import { prepararMandato, problemaBolsillos } from "../../utils/mandato";

const firma = (r: Reglas) => JSON.stringify(prepararMandato(r));

interface PropsEditor {
  guardadas: Reglas;
  alGuardar: () => Promise<void>;
  alcancias: Alcancia[] | null;
  errorAlcancias: string | null;
}

/** El borrador del mandato, su prueba (simulación) y el guardado. Se monta cuando ya hay reglas. */
const EditorMandato = ({ guardadas, alGuardar, alcancias, errorAlcancias }: PropsEditor) => {
  const [borrador, setBorrador] = useState<Reglas>(() => structuredClone(guardadas));
  const [estado, setEstado] = useState<{ tipo: "ok" | "error"; texto: string } | null>(null);
  const [guardando, setGuardando] = useState(false);

  // La primera prueba sale sola, con el mandato tal como está guardado.
  const simulacion = useConsulta(() => inteligenciaService.simularMandato(prepararMandato(borrador)), undefined,
    "No pude probar tus reglas. Intenta de nuevo en un momento.");
  const [probada, setProbada] = useState(() => firma(guardadas));
  const [probando, setProbando] = useState(false);

  const hayCambios = firma(borrador) !== firma(guardadas);
  const repetidas = problemaBolsillos(borrador) !== null;

  const cambiar = (cambio: (r: Reglas) => void) => {
    setBorrador((previo) => {
      const copia = structuredClone(previo);
      cambio(copia);
      return copia;
    });
    setEstado(null);
  };

  const probar = async () => {
    setProbando(true);
    setProbada(firma(borrador));
    await simulacion.recargar();
    setProbando(false);
  };

  const guardar = async () => {
    setGuardando(true);
    try {
      await reglasService.guardar(prepararMandato(borrador));
      await alGuardar();
      setEstado({ tipo: "ok", texto: "Reglas guardadas. BIA ya trabaja con ellas." });
    } catch (err) {
      setEstado({ tipo: "error", texto: getErrorMessage(err, "No se pudieron guardar tus reglas.") });
    } finally {
      setGuardando(false);
    }
  };

  return (
    <>
      <div className='encabezado-fila'>
        <header className='encabezado'>
          <h1 className='encabezado__titulo'>Reglas de BIA</h1>
          <p className='encabezado__bajada'>Las reglas que BIA no puede cruzar. Lo que se salga de ellas, te lo pregunta.</p>
        </header>
        <div className='acciones encabezado-fila__accion'>
          <button type='button' className='boton boton--contorno' disabled={probando} onClick={() => void probar()}>
            {probando ? "Probando…" : "Probar cambios"}
          </button>
          <button type='button' className='boton boton--primario' disabled={guardando || !hayCambios || repetidas}
                  onClick={() => void guardar()}>
            {guardando ? "Guardando…" : "Guardar reglas"}
          </button>
        </div>
      </div>
      {hayCambios && !estado && <p className='mandato__pendiente' role='status'>Tienes cambios sin guardar.</p>}
      {estado && <p className={`aviso ${estado.tipo === "ok" ? "aviso--exito" : "aviso--error"}`} role='status'>{estado.texto}</p>}

      <div className='mandato__columnas'>
        <div className='mandato__bloques'>
          <BloqueCobro reglas={borrador} cambiar={cambiar} alcancias={alcancias} errorAlcancias={errorAlcancias} />
          <BloqueBolsillos reglas={borrador} cambiar={cambiar} alcancias={alcancias} />
          <BloqueLimites reglas={borrador} cambiar={cambiar} />
          <BloqueGastos reglas={borrador} cambiar={cambiar} />
        </div>
        <aside className='mandato__lateral'>
          <PanelEnPalabras reglas={borrador} alcancias={alcancias ?? []} />
        </aside>
      </div>

      <SimulacionMandato simulacion={simulacion.datos} error={simulacion.error} probando={probando}
                         desactualizada={firma(borrador) !== probada} alProbar={() => void probar()} />
    </>
  );
};

const MandatoPage = () => {
  const guardadas = useConsulta(reglasService.obtener, undefined, "No se pudieron cargar tus reglas.");
  const alcancias = useConsulta(cuentaService.alcancias, undefined, "No pude leer tus alcancías de belo.");

  return (
    <div className='pagina mandato'>
      {guardadas.datos ? (
        <EditorMandato guardadas={guardadas.datos} alGuardar={guardadas.recargar}
                       alcancias={alcancias.datos} errorAlcancias={alcancias.error} />
      ) : guardadas.error ? (
        <p className='aviso aviso--error'>{guardadas.error}</p>
      ) : (
        <div className='panel esqueleto esqueleto--alto' aria-label='Cargando tus reglas…' />
      )}
    </div>
  );
};

export default MandatoPage;
