import { useState } from "react";
import { useConsulta } from "../../hooks/useConsulta";
import type { Respuesta } from "../../interfaces/inteligencia/inteligencia.interface";
import { inteligenciaService } from "../../services/inteligencia.service";
import { formatearFecha } from "../../utils/formato";
import { getErrorMessage } from "../../utils/getErrorMessage";

/** Ejemplos fijos para empezar (actividad.dc.html). */
const EJEMPLOS = ["¿Por qué este mes ahorré menos?", "¿Cuánto llevo del presupuesto?", "¿Quién me paga normalmente?"];

/** "Pregúntale a BIA": POST /preguntas; las anteriores, de GET /preguntas. */
const PreguntaAgente = () => {
  const anteriores = useConsulta(() => inteligenciaService.preguntasAnteriores(6));
  const [pregunta, setPregunta] = useState("");
  const [ultima, setUltima] = useState<Respuesta | null>(null);
  const [preguntando, setPreguntando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const preguntar = async (texto: string) => {
    const limpia = texto.trim();
    if (limpia.length < 3) {
      setError("Escribe una pregunta un poco más larga.");
      return;
    }
    setPregunta(limpia);
    setPreguntando(true);
    setError(null);
    try {
      setUltima(await inteligenciaService.preguntar(limpia));
      void anteriores.recargar();
    } catch (err) {
      setError(getErrorMessage(err, "No pude responder ahora. Intenta de nuevo en un momento."));
    } finally {
      setPreguntando(false);
    }
  };

  // La respuesta visible: la recién hecha o, si no hay, la última guardada.
  const visible = ultima ?? anteriores.datos?.[0] ?? null;
  const previas = (anteriores.datos ?? []).filter((r) => r.id !== visible?.id).slice(0, 5);

  return (
    <section className='preguntar' aria-labelledby='titulo-preguntar'>
      <span className='chip-ia'>
        <svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='currentColor' strokeWidth='2.2'
             strokeLinecap='round' strokeLinejoin='round' aria-hidden='true'>
          <path d='M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z' />
        </svg>
        Responde la IA, solo con tus datos
      </span>
      <form className='preguntar__formulario' onSubmit={(e) => { e.preventDefault(); void preguntar(pregunta); }}>
        <label id='titulo-preguntar' htmlFor='pregunta' className='preguntar__titulo'>Pregúntale a BIA</label>
        <div className='preguntar__fila'>
          <input id='pregunta' className='campo-pildora campo-pildora--marca preguntar__campo' maxLength={300} value={pregunta}
                 placeholder='¿Por qué este mes ahorré menos?' disabled={preguntando} onChange={(e) => setPregunta(e.target.value)} />
          <button type='submit' className='boton boton--primario' disabled={preguntando}>
            {preguntando ? "Pensando…" : "Preguntar"}
          </button>
        </div>
      </form>
      <div className='preguntar__ejemplos'>
        {EJEMPLOS.map((e) => (
          <button key={e} type='button' className='boton boton--negro boton--chico' disabled={preguntando} onClick={() => void preguntar(e)}>
            {e}
          </button>
        ))}
      </div>

      <div aria-live='polite'>
        {error && <p className='aviso aviso--error'>{error}</p>}
        {visible && !preguntando && (
          <div className='preguntar__respuesta'>
            {visible.pregunta !== pregunta && <span className='preguntar__eco'>{visible.pregunta}</span>}
            <span className='preguntar__autor'>BIA</span>
            <p>{visible.respuesta}</p>
          </div>
        )}
      </div>

      {previas.length > 0 && (
        <details className='preguntar__anteriores'>
          <summary>Preguntas anteriores</summary>
          <ul>
            {previas.map((r) => (
              <li key={r.id ?? r.pregunta}>
                <strong>{r.pregunta}</strong>
                <span>{r.respuesta}</span>
                {r.fecha && <time dateTime={r.fecha}>{formatearFecha(r.fecha)}</time>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
};

export default PreguntaAgente;
