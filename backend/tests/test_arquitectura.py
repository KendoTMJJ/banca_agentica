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
    "contexto_desde_base": "el contexto lo arma el núcleo: usar tope_conversion_actual()",
    "contexto_del_nucleo": "el contexto lo arma el núcleo: usar tope_conversion_actual()",
    "ContextoEvaluacion": "el contexto lo arma el núcleo, nunca un agente",
    "tope_conversion": "usar tope_conversion_actual(): un solo cálculo, el del motor",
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


# Escritura de Belo: solo el ejecutor la usa, y solo dentro de ejecutar_operacion().
METODOS_ESCRITURA_BELO = {
    "cotizar_conversion", "cotizar_transferencia", "confirmar_operacion",      # Belo real (dos pasos)
    "mover_entre_cuentas", "convertir_moneda", "enviar_pago", "mover_a_rendimiento",   # nombres viejos
    "congelar_tarjeta", "descongelar_tarjeta",
}
# Disparadores de la demo: ningún agente los usa (son de la API).
METODOS_SOLO_DEMO = {
    "simular_deposito", "simular_aprobacion", "simular_deposito_en_alcancia",   # lo que hace la persona
    "simular_ingreso", "simular_cobro_tarjeta", "reiniciar_demo", "configurar_fallas",
}
ARCHIVOS_EJECUTORES = {"ejecutor.py"}


def _nombre_llamado(nodo: ast.Call) -> str | None:
    if isinstance(nodo.func, ast.Attribute):  # belo.enviar_pago(...)
        return nodo.func.attr
    if (isinstance(nodo.func, ast.Name) and nodo.func.id == "getattr" and len(nodo.args) >= 2
            and isinstance(nodo.args[1], ast.Constant) and isinstance(nodo.args[1].value, str)):
        return nodo.args[1].value  # getattr(belo, "enviar_pago")
    return None


def llamadas_prohibidas(codigo: str, es_ejecutor: bool = False) -> list[str]:
    prohibidos = METODOS_SOLO_DEMO | (set() if es_ejecutor else METODOS_ESCRITURA_BELO)
    problemas = []
    for nodo in ast.walk(ast.parse(codigo)):
        if isinstance(nodo, ast.Call) and (nombre := _nombre_llamado(nodo)) in prohibidos:
            motivo = "es un disparador de la demo (API)" if nombre in METODOS_SOLO_DEMO else \
                "escribir en Belo solo lo hace el ejecutor, vía ejecutar_operacion()"
            problemas.append(f"línea {nodo.lineno}: {nombre}(): {motivo}")
    return problemas


def archivos_vigilados() -> list[Path]:
    return [p for carpeta in CARPETAS_VIGILADAS if carpeta.exists() for p in carpeta.rglob("*.py")]


@pytest.mark.parametrize("archivo", archivos_vigilados(), ids=lambda p: str(p.relative_to(RAIZ)))
def test_los_agentes_no_usan_atajos_del_nucleo(archivo):
    codigo = archivo.read_text(encoding="utf-8")
    problemas = importaciones_prohibidas(codigo) + llamadas_prohibidas(codigo, archivo.name in ARCHIVOS_EJECUTORES)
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
    "from backend.core.reglas import contexto_desde_base",
    "from backend.core.reglas import ContextoEvaluacion",
    "from backend.core.reglas import tope_conversion",
    "from backend.core.decision import contexto_del_nucleo",
])
def test_detecta_importaciones_prohibidas(codigo):
    assert importaciones_prohibidas(codigo) != []


@pytest.mark.parametrize("codigo", [
    "from backend.core.decision import decidir_operacion",
    "from backend.core.ejecucion import ejecutar_operacion",
    "from backend.core.operaciones import guardar_operacion, obtener_operacion, guardar_explicacion",
    "from backend.core.modelos import Operacion, EstadoOperacion",
    "from backend.core.reglas import obtener_reglas",
    "from backend.core.decision import tope_conversion_actual",
    "from backend.belo import obtener_belo",
])
def test_permite_el_camino_seguro(codigo):
    assert importaciones_prohibidas(codigo) == []


@pytest.mark.parametrize("codigo", [
    "obtener_belo().enviar_pago('x', '1', 'USD', 'c', 'k')",
    "belo.convertir_moneda('USD', 'ARS', '10', 'k')",
    "f = getattr(belo, 'mover_entre_cuentas')",
    "belo.reiniciar_demo()",
    "belo.confirmar_operacion('tx-1', 'conversion')",
    "obtener_belo().cotizar_transferencia('alias.x', 'ALIAS', '1', 'ARS')",
    "belo.simular_aprobacion('tx-1')",
])
def test_detecta_escrituras_de_belo_fuera_del_ejecutor(codigo):
    assert llamadas_prohibidas(codigo) != []


def test_el_ejecutor_si_puede_escribir_pero_no_disparar_la_demo():
    assert llamadas_prohibidas("belo.enviar_pago('x', '1', 'USD', 'c', 'k')", es_ejecutor=True) == []
    assert llamadas_prohibidas("belo.simular_ingreso('x', '1', 'USD')", es_ejecutor=True) != []


def test_las_lecturas_de_belo_estan_permitidas():
    codigo = "belo.obtener_saldos(); belo.obtener_cotizacion('USD', 'ARS'); belo.listar_suscripciones()"
    assert llamadas_prohibidas(codigo) == []
