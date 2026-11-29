"""Grafo del flujo de un ingreso (LangGraph). Lo llama la API.

```
START → planificador → ingresos ─┐
        ┌────────────────────────┘
        ▼
  decidir_ingresos → ejecutar_ingresos → esperar_ingresos ──(todo resuelto)──► pagos
        ▲                                     │ (algo pendiente: pausa)
        └─────────────────────────────────────┘
  pagos → decidir_pagos → ejecutar_pagos → esperar_pagos ──(todo resuelto)──► reparto
        ▲                                     │
        └─────────────────────────────────────┘
  reparto ──(no sobró nada)──► END
     │ ▲ ajustar
     ▼ │
  consultar_persona ──rechazar──► END        (pausa: la persona aprueba, ajusta o rechaza)
     │ aprobar
     ▼
  crear_reparto → decidir_reparto → ejecutar_reparto → esperar_reparto ──► END
```

**Reparto del sobrante.** Con los gastos fijos ya resueltos, el agente de reparto propone qué
hacer con lo que sobra (alcancía de ahorro o dejarlo en la cuenta) y el flujo se pausa en
``consultar_persona``. La persona responde con ``responder_reparto(thread_id, pedido)``: si
ajusta, se rehace la propuesta (como máximo ``MAX_RONDAS``); si aprueba, se crea la operación
de ahorro y pasa por el motor como cualquier otra; si rechaza, el sobrante queda en la cuenta.
Un ``reanudar_flujo`` genérico en esa pausa no decide nada: vuelve a esperar a la persona.

Cada fase (ingresos, pagos) decide sus propuestas con el motor, ejecuta las aprobadas y
ESPERA hasta que todas queden resueltas (``ejecutada``, ``fallida``, ``rechazada`` o
``bloqueada``). Mientras haya algo pendiente, el flujo se pausa con ``interrupt()``:

- ``requiere_aprobacion``: espera a la persona (aprueba o rechaza por la API).
- ``esperando_confirmacion``: Belo le pidió a la persona que apruebe (conversión o pago).
- ``aprobada`` que Belo todavía no pudo ejecutar, o ``propuesta`` sin decidir (Belo caído).
- ``desconocida``: espera la reconciliación (la dispara la API).

``esperando_persona`` (mover la plata de impuestos o ahorro a su alcancía) NO frena: puede
tardar días, y el motor ya la cuenta como comprometida. El flujo termina si solo queda eso.

Después de cualquiera de esas acciones (la API o el verificador), se llama a
``reanudar_flujo(thread_id)``: la fase vuelve a decidir y ejecutar lo que falte, y solo sigue
cuando ya nada la frena.

**Por qué pagos espera a ingresos.** El motor mira el saldo actual: si los pagos en pesos se
deciden antes de que la conversión se ejecute (incluida su aprobación, si la pidió), el alquiler
queda bloqueado por saldo, y como su id es fijo dentro del flujo, no se puede re-proponer hasta
el próximo. El grafo lo garantiza: el nodo ``pagos`` no corre hasta que la fase de ingresos
terminó.

**Seguridad.** El grafo no aprueba nada: solo pausa. Nada con efectos corre antes del
``interrupt()`` (al reanudar, el nodo se ejecuta desde el principio). El estado guarda ids:
la fuente de verdad es SQLite, y cada nodo vuelve a leer las operaciones. Decidir y ejecutar
son idempotentes, así que repetir un nodo nunca duplica un movimiento.

**Avisos.** Los avisos del planificador y de pagos se registran en la bitácora (además del
estado), para que la persona los vea. Van a la primera operación del agente; si no propuso
ninguna, a la primera del flujo.
"""

import operator
import sqlite3
import threading
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from backend import config, contexto
from backend.agentes.avisos import registrar_avisos
from backend.agentes.ejecutor import ejecutar_aprobadas
from backend.agentes.ingresos import EventoIngreso, nodo_ingresos
from backend.agentes.pagos import nodo_pagos
from backend.agentes.planificador import crear_nodo_planificador, nodo_planificador
from backend.agentes.reparto import (
    PedidoPersona,
    crear_nodo_reparto,
    nodo_consultar_persona,
    nodo_crear_reparto,
    nodo_reparto,
    ruta_tras_consultar,
)
from backend.belo import ErrorBeloNoDisponible, obtener_belo
from backend.core.decision import decidir_operacion
from backend.core.modelos import Agente, EstadoOperacion, Operacion
from backend.core.operaciones import obtener_operacion

# Una operación en estos estados ya no espera nada: la fase puede terminar.
ESTADOS_RESUELTOS = {
    EstadoOperacion.EJECUTADA,
    EstadoOperacion.FALLIDA,
    EstadoOperacion.RECHAZADA,
    EstadoOperacion.BLOQUEADA,
}
# Esperan a que la persona mueva la plata a su alcancía (impuestos y ahorro): puede tardar días.
# No frenan el flujo: el motor ya las cuenta como comprometidas, así que ningún pago usa esa plata,
# y el verificador las resuelve sin necesidad del flujo. Si solo queda esto, el flujo termina.
ESTADOS_QUE_NO_FRENAN = {EstadoOperacion.ESPERANDO_PERSONA}
FASES = {"ingresos": Agente.INGRESOS, "pagos": Agente.PAGOS, "reparto": Agente.REPARTO}


class EstadoGrafo(TypedDict):
    evento: dict  # {"tipo": "ingreso", "ingreso_id", "cliente", "monto", "moneda"}
    plan: dict | None  # PlanFinanciero serializado (lo deja el planificador)
    reparto: dict | None  # PropuestaReparto vigente (la deja el agente de reparto)
    respuesta_reparto: dict | None  # PedidoPersona: lo que respondió la persona a esa propuesta
    ids_operaciones: Annotated[list[str], operator.add]  # cada nodo devuelve SOLO lo nuevo
    errores: Annotated[list[str], operator.add]


class FlujoNoEncontrado(LookupError):
    """No hay un flujo con ese thread_id (la API responde 404)."""


class SinPropuestaPendiente(LookupError):
    """El flujo no está esperando una respuesta al reparto (la API responde 409)."""


# ---------------------------------------------------------------- lecturas del estado


def _operaciones(estado: EstadoGrafo, fase: str) -> list[Operacion]:
    """Operaciones de la fase, leídas de SQLite (sin repetir, en el orden en que se propusieron)."""
    agente = FASES[fase]
    ops = [obtener_operacion(op_id) for op_id in dict.fromkeys(estado.get("ids_operaciones", []))]
    return [op for op in ops if op.agente == agente]


def pendientes(estado: EstadoGrafo, fase: str) -> list[Operacion]:
    """Lo que frena la fase: todo lo no resuelto, salvo lo que solo espera a la persona en su alcancía.

    ``esperando_confirmacion`` SÍ frena: la conversión tiene que estar aprobada en Belo antes de
    decidir los pagos en pesos (si no, el alquiler queda bloqueado por saldo).
    """
    return [
        op for op in _operaciones(estado, fase)
        if op.estado not in ESTADOS_RESUELTOS and op.estado not in ESTADOS_QUE_NO_FRENAN
    ]


# ---------------------------------------------------------------- nodos de cada fase


def _nodo_decidir(fase: str) -> Callable[[EstadoGrafo], dict]:
    def nodo(estado: EstadoGrafo) -> dict:
        errores: list[str] = []
        belo = obtener_belo()
        for op in _operaciones(estado, fase):
            if op.estado != EstadoOperacion.PROPUESTA:
                continue
            try:
                decidir_operacion(op.id, belo=belo)  # idempotente; el núcleo arma el contexto
            except ErrorBeloNoDisponible:
                # El núcleo ya lo registró en la bitácora; queda en 'propuesta' y se retoma al reanudar.
                errores.append(f"decidir: Belo no respondió al decidir {op.id}; queda sin decidir.")
        return {"errores": errores}

    return nodo


def _nodo_ejecutar(fase: str) -> Callable[[EstadoGrafo], dict]:
    def nodo(estado: EstadoGrafo) -> dict:
        ids = [op.id for op in _operaciones(estado, fase)]
        return {"errores": ejecutar_aprobadas(ids, obtener_belo())}

    return nodo


def _nodo_esperar(fase: str) -> Callable[[EstadoGrafo], dict]:
    def nodo(estado: EstadoGrafo) -> dict:
        faltan = pendientes(estado, fase)
        if faltan:
            # Nada con efectos antes de interrupt(): al reanudar, este nodo corre desde el principio.
            interrupt({
                "fase": fase,
                "pendientes": [{"op_id": op.id, "tipo": op.tipo.value, "estado": op.estado.value} for op in faltan],
            })
        return {}

    return nodo


def _ruta_tras_esperar(fase: str, siguiente: str) -> Callable[[EstadoGrafo], str]:
    """Si algo sigue pendiente (se aprobó, se reconcilió o hay que reintentar), la fase se repite."""

    def ruta(estado: EstadoGrafo) -> str:
        return f"decidir_{fase}" if pendientes(estado, fase) else siguiente

    return ruta


def _ruta_tras_consultar(estado: EstadoGrafo) -> str:
    """Tras la respuesta de la persona al reparto (``ruta_tras_consultar`` usa "fin" para terminar)."""
    ruta = ruta_tras_consultar(estado)
    return END if ruta == "fin" else ruta


# ---------------------------------------------------------------- avisos de los agentes a la bitácora


def _con_avisos(nodo: Callable, fase: str, avisos_previos: str | None = None) -> Callable:
    """Envuelve el nodo de un agente para que sus avisos también queden en la bitácora.

    ``avisos_previos``: prefijo de avisos que dejó un nodo anterior sin operaciones propias
    (el planificador), que se registran junto con los de este agente.
    """

    def envuelto(estado: EstadoGrafo, config: RunnableConfig) -> dict:
        salida = nodo(estado, config)
        mensajes = list(salida.get("errores", []))
        if avisos_previos:
            mensajes = [e for e in estado.get("errores", []) if e.startswith(avisos_previos)] + mensajes
        if mensajes:
            destino = next(iter(salida.get("ids_operaciones", [])), None) or next(
                iter(estado.get("ids_operaciones", [])), None
            )
            if destino is not None:
                registrar_avisos(destino, mensajes)
        return salida

    envuelto.__name__ = f"{fase}_con_avisos"
    return envuelto


# ---------------------------------------------------------------- construcción


def construir_grafo(checkpointer: Any, llm: Any = None, usar_llm_del_entorno: bool = True,
                    llm_reparto: Any = None):
    """Compila el grafo.

    ``llm``: modelo para el planificador; ``llm_reparto``: para el agente de reparto. Si son None
    y ``usar_llm_del_entorno``, se usa el de ``MODELO_LLM`` (o el respaldo si no hay). Con
    ``usar_llm_del_entorno=False`` y sin modelo, siempre respaldo (pruebas).
    """
    if llm is not None or not usar_llm_del_entorno:
        planificador = crear_nodo_planificador(llm)
    else:
        planificador = nodo_planificador
    if llm_reparto is not None or not usar_llm_del_entorno:
        reparto = crear_nodo_reparto(llm_reparto)
    else:
        reparto = nodo_reparto

    constructor = StateGraph(EstadoGrafo)
    constructor.add_node("planificador", planificador)
    constructor.add_node("ingresos", _con_avisos(nodo_ingresos, "ingresos", avisos_previos="planificador:"))
    constructor.add_node("pagos", _con_avisos(nodo_pagos, "pagos"))
    constructor.add_node("reparto", _con_avisos(reparto, "reparto"))
    constructor.add_node("consultar_persona", nodo_consultar_persona)
    constructor.add_node("crear_reparto", _con_avisos(nodo_crear_reparto, "reparto", avisos_previos="reparto:"))
    for fase in FASES:
        constructor.add_node(f"decidir_{fase}", _nodo_decidir(fase))
        constructor.add_node(f"ejecutar_{fase}", _nodo_ejecutar(fase))
        constructor.add_node(f"esperar_{fase}", _nodo_esperar(fase))
        constructor.add_edge(f"decidir_{fase}", f"ejecutar_{fase}")
        constructor.add_edge(f"ejecutar_{fase}", f"esperar_{fase}")

    constructor.add_edge(START, "planificador")
    constructor.add_edge("planificador", "ingresos")
    constructor.add_edge("ingresos", "decidir_ingresos")
    constructor.add_conditional_edges(
        "esperar_ingresos", _ruta_tras_esperar("ingresos", "pagos"), ["decidir_ingresos", "pagos"]
    )
    constructor.add_edge("pagos", "decidir_pagos")
    constructor.add_conditional_edges(
        "esperar_pagos", _ruta_tras_esperar("pagos", "reparto"), ["decidir_pagos", "reparto"]
    )
    constructor.add_conditional_edges(
        "reparto", lambda estado: "consultar_persona" if estado.get("reparto") else END, ["consultar_persona", END]
    )
    constructor.add_conditional_edges(
        "consultar_persona",
        _ruta_tras_consultar,
        ["consultar_persona", "reparto", "crear_reparto", END],
    )
    constructor.add_edge("crear_reparto", "decidir_reparto")
    constructor.add_conditional_edges(
        "esperar_reparto", _ruta_tras_esperar("reparto", END), ["decidir_reparto", END]
    )
    return constructor.compile(checkpointer=checkpointer)


_grafos: dict[str | None, Any] = {}
_candado_grafo = threading.Lock()


def obtener_grafo():
    """El grafo del usuario actual, con sus checkpoints (``datos/usuarios/<id>/checkpoints.sqlite``).
    Sin usuario (demo, pruebas): ``backend/datos/checkpoints.sqlite``. Uno por usuario y proceso."""
    usuario = contexto.usuario()
    grafo = _grafos.get(usuario)
    if grafo is None:
        with _candado_grafo:
            grafo = _grafos.get(usuario)
            if grafo is None:
                ruta = config.ruta_checkpoints()
                ruta.parent.mkdir(parents=True, exist_ok=True)
                conexion = sqlite3.connect(ruta, check_same_thread=False)
                grafo = _grafos[usuario] = construir_grafo(SqliteSaver(conexion))
    return grafo


# ---------------------------------------------------------------- lo que llama la API

# Un flujo a la vez por thread_id: dos aprobaciones simultáneas no reanudan el mismo hilo en paralelo.
_candados: dict[str, threading.Lock] = {}
_candado_candados = threading.Lock()


def _candado(thread_id: str) -> threading.Lock:
    with _candado_candados:
        return _candados.setdefault(thread_id, threading.Lock())


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def iniciar_flujo(evento: dict, grafo=None) -> str:
    """Arranca el flujo de un ingreso ya registrado por la API. Devuelve el ``thread_id``.

    Idempotente: si el ingreso ya tiene flujo, lo retoma (o no hace nada si terminó).

    Corre hasta terminar o hasta la primera pausa (algo espera a la persona o a Belo).
    Lanza ``ValidationError`` (un ``ValueError``) si el evento es inválido: no se crea el flujo.
    """
    datos = EventoIngreso.model_validate(evento)
    grafo = grafo or obtener_grafo()
    # Un flujo por ingreso: reintentar (POST /demo/ingreso/{id}/procesar) retoma el mismo flujo en
    # vez de abrir otro que quedaría colgado y propondría pagos con otras claves (pago doble).
    thread_id = f"ingreso_{datos.ingreso_id}"
    config = _config(thread_id)
    with _candado(thread_id):
        foto = grafo.get_state(config)
        if not foto.values:
            grafo.invoke({"evento": evento, "plan": None, "reparto": None, "respuesta_reparto": None,
                          "ids_operaciones": [], "errores": []}, config)
        elif foto.next:
            en_pausa = any(tarea.interrupts for tarea in foto.tasks)
            grafo.invoke(Command(resume=True) if en_pausa else None, config)
    return thread_id


def reanudar_flujo(thread_id: str, grafo=None) -> None:
    """Retoma un flujo en pausa: tras aprobar o rechazar, reconciliar, o cuando Belo vuelve.

    La persona ya decidió por la API: aquí no se aprueba nada, solo se vuelve a mirar el estado
    real en SQLite. Si el flujo ya terminó, no hace nada. Si un corte lo dejó a mitad de un nodo,
    sigue desde el último checkpoint (los nodos son idempotentes).
    Lanza ``FlujoNoEncontrado`` si el thread_id no existe.
    """
    grafo = grafo or obtener_grafo()
    config = _config(thread_id)
    with _candado(thread_id):
        foto = grafo.get_state(config)
        if not foto.values:
            raise FlujoNoEncontrado(f"No hay un flujo con thread_id {thread_id}")
        if not foto.next:
            return  # ya terminó
        en_pausa = any(tarea.interrupts for tarea in foto.tasks)
        grafo.invoke(Command(resume=True) if en_pausa else None, config)


def responder_reparto(thread_id: str, pedido: dict, grafo=None) -> None:
    """La persona responde la propuesta de reparto: aprobar, ajustar o rechazar.

    Lanza ``ValidationError`` (un ``ValueError``) si el pedido es inválido, ``FlujoNoEncontrado``
    si el flujo no existe y ``SinPropuestaPendiente`` si no está esperando esa respuesta.
    """
    datos = PedidoPersona.model_validate(pedido).model_dump(mode="json")
    grafo = grafo or obtener_grafo()
    config = _config(thread_id)
    with _candado(thread_id):
        foto = grafo.get_state(config)
        if not foto.values:
            raise FlujoNoEncontrado(f"No hay un flujo con thread_id {thread_id}")
        esperando = any(tarea.name == "consultar_persona" and tarea.interrupts for tarea in foto.tasks)
        if not esperando:
            raise SinPropuestaPendiente(f"El flujo {thread_id} no está esperando una respuesta al reparto")
        grafo.invoke(Command(resume=datos), config)


def estado_flujo(thread_id: str, grafo=None) -> dict:
    """Para la API: si el flujo terminó y, si está en pausa, qué espera."""
    grafo = grafo or obtener_grafo()
    foto = grafo.get_state(_config(thread_id))
    if not foto.values:
        raise FlujoNoEncontrado(f"No hay un flujo con thread_id {thread_id}")
    esperando = [i.value for tarea in foto.tasks for i in tarea.interrupts]
    return {
        "thread_id": thread_id,
        "terminado": not foto.next,
        "esperando": esperando,
        "ids_operaciones": list(dict.fromkeys(foto.values.get("ids_operaciones", []))),
        "plan": foto.values.get("plan"),
        "reparto": foto.values.get("reparto"),
    }
