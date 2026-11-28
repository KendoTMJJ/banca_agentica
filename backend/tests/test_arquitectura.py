"""Prueba de arquitectura: los agentes solo usan el camino seguro del núcleo.

Los agentes PROPONEN (guardar_operacion), piden DECIDIR (decidir_operacion) y EJECUTAN
(ejecutar_operacion). Nunca cambian estados a mano, aplican decisiones propias, aprueban
en nombre de la persona, registran ingresos ni tocan reglas o idempotencia.

Si esta prueba falla en un PR de agentes/, no se arregla la prueba: se arregla el agente.
"""

import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1] / "src" / "backend"
CARPETAS_VIGILADAS = [RAIZ / "agentes"]

MODULOS_PROHIBIDOS = {
    "backend.core._llaves": "las llaves son del motor y de la persona",
    "backend.core.maquina_estados": "los estados los cambia el núcleo",
    "backend.core.idempotencia": "usar ejecutar_operacion()",
    "backend.core.reconciliacion": "la reconciliación la dispara la API",
    "backend.core.ingresos": "los ingresos los registra la API",
    "backend.core.db": "nada de SQL desde los agentes",
}
NOMBRES_PROHIBIDOS = {
    "aplicar_decision": "usar decidir_operacion()",
    "transicionar": "los estados los cambia el núcleo",
    "evaluar": "usar decidir_operacion(): el contexto lo arma el núcleo",
    "aprobar_operacion": "solo la persona aprueba, desde la API",
    "rechazar_operacion": "solo la persona rechaza, desde la API",
    "registrar_ingreso": "los ingresos los registra la API",
    "guardar_reglas": "solo la persona cambia sus reglas",
    "gestor_idempotencia": "usar ejecutar_operacion()",
    "LLAVE_MOTOR": "las llaves son del motor",
    "LLAVE_PERSONA": "las llaves son de la persona",
}


def importaciones_prohibidas(codigo: str) -> list[str]:
    problemas = []
    for nodo in ast.walk(ast.parse(codigo)):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                if alias.name in MODULOS_PROHIBIDOS:
                    problemas.append(f"import {alias.name}: {MODULOS_PROHIBIDOS[alias.name]}")
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            if nodo.module in MODULOS_PROHIBIDOS:
                problemas.append(f"from {nodo.module}: {MODULOS_PROHIBIDOS[nodo.module]}")
            for alias in nodo.names:
                if alias.name in NOMBRES_PROHIBIDOS:
                    problemas.append(f"from {nodo.module} import {alias.name}: {NOMBRES_PROHIBIDOS[alias.name]}")
                if f"{nodo.module}.{alias.name}" in MODULOS_PROHIBIDOS:
                    problemas.append(f"from {nodo.module} import {alias.name}: módulo prohibido")
    return problemas


def archivos_vigilados() -> list[Path]:
    return [p for carpeta in CARPETAS_VIGILADAS if carpeta.exists() for p in carpeta.rglob("*.py")]


@pytest.mark.parametrize("archivo", archivos_vigilados(), ids=lambda p: str(p.relative_to(RAIZ)))
def test_los_agentes_no_usan_atajos_del_nucleo(archivo):
    problemas = importaciones_prohibidas(archivo.read_text(encoding="utf-8"))
    assert problemas == [], f"{archivo.name} usa partes que no le corresponden:\n" + "\n".join(problemas)


# ---------------------------------------------------------------- la prueba se prueba a sí misma


@pytest.mark.parametrize("codigo", [
    "from backend.core.maquina_estados import transicionar",
    "from backend.core.decision import aprobar_operacion",
    "from backend.core.reglas import evaluar",
    "import backend.core._llaves",
    "from backend.core import ingresos",
    "from backend.core.ingresos import registrar_ingreso",
    "from backend.core.idempotencia import gestor_idempotencia",
])
def test_detecta_importaciones_prohibidas(codigo):
    assert importaciones_prohibidas(codigo) != []


@pytest.mark.parametrize("codigo", [
    "from backend.core.decision import decidir_operacion",
    "from backend.core.ejecucion import ejecutar_operacion",
    "from backend.core.operaciones import guardar_operacion, obtener_operacion, guardar_explicacion",
    "from backend.core.modelos import Operacion, EstadoOperacion",
    "from backend.core.reglas import obtener_reglas",
    "from backend.belo import obtener_belo",
])
def test_permite_el_camino_seguro(codigo):
    assert importaciones_prohibidas(codigo) == []
