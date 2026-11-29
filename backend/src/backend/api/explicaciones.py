"""Explicaciones con visuales: qué pasó con un ingreso o una operación, y por qué.

Los números de los visuales salen de datos reales; la IA (si hay modelo) solo reescribe las frases.
``?ia=false`` fuerza las frases de plantilla (más rápido y sin gastar cuota).
"""

from fastapi import APIRouter, HTTPException

from backend.agentes.explicador import Explicacion, explicar_ingreso, explicar_operacion
from backend.api.dependencias import BeloDep
from backend.core.ingresos import obtener_ingreso
from backend.core.modelos import TIPOS_POR_INGRESO, Operacion, clave_de_intencion
from backend.core.operaciones import (
    listar_operaciones,
    obtener_operacion,
    obtener_por_clave,
)
from backend.core.reglas import obtener_reglas

router = APIRouter(prefix="/explicaciones", tags=["explicaciones"])


def _operaciones_del_ingreso(ingreso_id: str) -> list[Operacion]:
    """Las del flujo del ingreso (impuestos, ahorro, conversión y pagos) más las de su clave por intención."""
    por_id = {op.id: op for op in listar_operaciones(thread_id=f"ingreso_{ingreso_id}", limite=500)}
    ingresos = obtener_reglas().ingresos
    claves = [clave_de_intencion(tipo, "", ingreso_id) for tipo in TIPOS_POR_INGRESO]
    claves += [clave_de_intencion("separar_impuestos", "", ingreso_id, o.alcancia) for o in ingresos.obligaciones]
    claves += [clave_de_intencion("ahorro_rendimiento", "", ingreso_id, b.alcancia) for b in ingresos.bolsillos]
    for clave in claves:
        op = obtener_por_clave(clave)
        if op is not None:
            por_id.setdefault(op.id, op)
    return list(por_id.values())


@router.get("/ingreso/{ingreso_id}", response_model=Explicacion)
def explicar_un_ingreso(ingreso_id: str, belo: BeloDep, ia: bool = True):
    ingreso = obtener_ingreso(ingreso_id)
    if ingreso is None:
        raise HTTPException(status_code=404, detail=f"No existe el ingreso {ingreso_id}")
    return explicar_ingreso(ingreso, _operaciones_del_ingreso(ingreso_id), con_ia=ia, belo=belo)


@router.get("/operacion/{op_id}", response_model=Explicacion)
def explicar_una_operacion(op_id: str, belo: BeloDep, ia: bool = True):
    op = obtener_operacion(op_id)   # 404 si no existe
    ingreso = obtener_ingreso(op.ingreso_id) if op.ingreso_id else None
    return explicar_operacion(op, ingreso, con_ia=ia, belo=belo)
