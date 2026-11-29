"""Lo que la IA aporta alrededor del motor: simular el mandato, responder preguntas, diagnosticar.

Nada de esto decide ni mueve dinero: el motor sigue siendo determinista y el ejecutor el único que
escribe en Belo.
"""

from fastapi import APIRouter, HTTPException

from backend.agentes.consultor import PreguntaEntrada, Respuesta, responder
from backend.agentes.diagnostico import Diagnostico, diagnosticar
from backend.agentes.simulador_mandato import Simulacion, simular_mandato
from backend.api.dependencias import BeloDep
from backend.core.analisis import guardar_analisis, listar_analisis
from backend.core.modelos import Reglas
from backend.core.operaciones import obtener_operacion
from backend.core.reglas import obtener_reglas

router = APIRouter(tags=["inteligencia"])


@router.post("/mandato/simular", response_model=Simulacion)
def simular(belo: BeloDep, borrador: Reglas | None = None):
    """Cómo le iría a la persona con su mandato (o con un borrador, sin guardarlo) en cuatro meses posibles."""
    simulacion = simular_mandato(borrador or obtener_reglas(), belo)
    simulacion.id, simulacion.fecha = guardar_analisis("simulacion", simulacion.model_dump(mode="json",
                                                                                           exclude={"id", "fecha"}))
    return simulacion


@router.post("/preguntas", response_model=Respuesta)
def preguntar(cuerpo: PreguntaEntrada, belo: BeloDep):
    """La persona pregunta por sus decisiones ("¿por qué ahorré menos?"). Responde con sus datos."""
    respuesta = responder(cuerpo.pregunta, belo)
    respuesta.id, respuesta.fecha = guardar_analisis("pregunta", respuesta.model_dump(mode="json",
                                                                                      exclude={"id", "fecha"}))
    return respuesta


@router.get("/preguntas", response_model=list[Respuesta])
def preguntas_anteriores(limite: int = 20):
    return [Respuesta.model_validate(d) for d in listar_analisis("pregunta", max(1, min(limite, 50)))]


@router.get("/diagnostico/{op_id}", response_model=Diagnostico)
def ver_diagnostico(op_id: str):
    """Qué pasó con una operación que no se completó y qué se puede hacer. 404 si salió bien o sigue en curso."""
    diagnostico = diagnosticar(obtener_operacion(op_id))
    if diagnostico is None:
        raise HTTPException(status_code=404, detail="Esta operación no tuvo problemas")
    return diagnostico
