"""Verificación: cierra lo que esperaba a la persona en Belo y reanuda los flujos.

- ``verificar_y_reanudar``: reconcilia lo ``desconocida``, verifica lo que espera la confirmación
  en Belo o el movimiento a la alcancía y, por cada flujo con algo cerrado, lo reanuda (los pagos
  de facturas no tienen grafo: no hay nada que reanudar).
- ``POST /verificacion``: lo mismo a pedido (el botón de la demo).
- ``Vigia``: lo corre cada ``BELO_VERIFICAR_SEGUNDOS`` en un hilo aparte.
"""

import threading

from fastapi import APIRouter
from pydantic import BaseModel

from backend import contexto
from backend.agentes.facturas import PREFIJO_HILO
from backend.api.dependencias import BeloDep, Flujo, FlujoDep, log
from backend.api.dependencias import usuarios_para_vigias as _usuarios
from backend.core.bitacora import registrar_evento
from backend.core.modelos import EstadoOperacion, Operacion
from backend.core.reconciliacion import reconciliar_pendientes
from backend.core.verificacion import verificar_pendientes

router = APIRouter(prefix="/verificacion", tags=["verificacion"])
_candado = threading.Lock()   # el vigía y el botón no verifican a la vez


class ResultadoVerificacionVista(BaseModel):
    cerradas: list[Operacion]
    pendientes: int
    belo_respondio: bool
    flujos_reanudados: list[str]


def verificar_y_reanudar(belo, flujo: Flujo) -> ResultadoVerificacionVista:
    with _candado:
        reconciliadas = [op for op in reconciliar_pendientes(belo) if op.estado != EstadoOperacion.DESCONOCIDA]
        resultado = verificar_pendientes(belo)
    cerradas = reconciliadas + resultado.cerradas
    reanudados: list[str] = []
    for thread_id in dict.fromkeys(op.thread_id for op in cerradas):
        if thread_id.startswith(PREFIJO_HILO):
            continue
        try:
            flujo.reanudar(thread_id)
            reanudados.append(thread_id)
        except Exception as error:  # noqa: BLE001 — el estado ya quedó guardado; se reanuda la próxima vez
            log.exception("No se pudo reanudar el flujo %s tras verificar", thread_id)
            for op in cerradas:
                if op.thread_id == thread_id:
                    registrar_evento(op.id, "error",
                                     f"No se pudo reanudar el flujo tras verificar: {type(error).__name__}")
    return ResultadoVerificacionVista(cerradas=cerradas, pendientes=resultado.pendientes,
                                      belo_respondio=resultado.belo_respondio, flujos_reanudados=reanudados)


@router.post("", response_model=ResultadoVerificacionVista)
def verificar(belo: BeloDep, flujo: FlujoDep):
    """Revisa en Belo lo que espera a la persona y reanuda los flujos. Seguro de repetir."""
    return verificar_y_reanudar(belo, flujo)


class Vigia:
    """Corre ``verificar_y_reanudar`` cada N segundos. Un error no lo detiene."""

    def __init__(self, obtener_belo, obtener_flujo, segundos: float) -> None:
        self._obtener_belo, self._obtener_flujo, self._segundos = obtener_belo, obtener_flujo, segundos
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def _ciclo(self) -> None:
        while not self._parar.wait(self._segundos):
            for usuario in _usuarios():
                if self._parar.is_set():
                    return
                with contexto.como_usuario(usuario):
                    try:
                        resultado = verificar_y_reanudar(self._obtener_belo(), self._obtener_flujo())
                        if resultado.cerradas:
                            log.info("Verificación: %d operación(es) cerradas", len(resultado.cerradas))
                    except Exception as error:  # noqa: BLE001 — sigue con la siguiente persona
                        log.warning("No se pudo verificar en Belo (%s)", type(error).__name__)

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._ciclo, name="vigia-verificacion", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self._hilo is not None:
            self._hilo.join(timeout=5)
