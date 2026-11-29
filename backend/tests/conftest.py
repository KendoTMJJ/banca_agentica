import os
from decimal import Decimal

import pytest

# Antes de importar la app: las pruebas nunca leen backend/.env (no deben usar claves ni LLM reales).
os.environ["BANCA_CARGAR_ENV"] = "false"
os.environ["BELO_MODO"] = "simulado"      # las pruebas nunca hablan con Belo real

from backend.core._llaves import LLAVE_MOTOR
from backend.core.db import configurar_bd, inicializar_bd
from backend.core.maquina_estados import aplicar_decision, transicionar
from backend.core.modelos import Decision, Operacion, TipoDecision
from backend.core.operaciones import guardar_operacion


def _apartados_de_la_demo_por_defecto() -> None:
    """La app arranca sin apartados (la persona agrega los suyos). Casi todas las pruebas se
    escribieron con los de la demo (Impuestos 20% en la alcancía 1 y el bolsillo Ahorro en la 2):
    en las pruebas son el valor por defecto. Se aplica al importar, antes que los módulos de prueba
    (algunos arman reglas a nivel de módulo). Una prueba que quiera "sin apartados" los pasa vacíos."""
    from backend.core.modelos import Reglas, ReglasIngresos, reglas_ingresos_de_la_demo
    campos = ReglasIngresos.model_fields
    campos["obligaciones"].default_factory = lambda: reglas_ingresos_de_la_demo().obligaciones
    campos["bolsillos"].default_factory = lambda: reglas_ingresos_de_la_demo().bolsillos
    ReglasIngresos.model_rebuild(force=True)
    Reglas.model_rebuild(force=True)   # Reglas lleva una copia del esquema de ReglasIngresos


_apartados_de_la_demo_por_defecto()


@pytest.fixture(autouse=True)
def bd_temporal(tmp_path):
    """Cada prueba usa su propia base de datos vacía."""
    configurar_bd(tmp_path / "prueba.sqlite")
    inicializar_bd()
    yield


@pytest.fixture
def crear_operacion():
    def _crear(**cambios) -> Operacion:
        datos = {
            "thread_id": "hilo-1",
            "agente": "ingresos",
            "tipo": "separar_impuestos",
            "monto": Decimal("200.00"),
            "moneda": "USD",
            "origen": "cuenta_usd",
            "destino": "1",
            "motivo": "20% para impuestos",
        }
        datos.update(cambios)
        return guardar_operacion(Operacion(**datos))

    return _crear


@pytest.fixture
def decidir():
    """Simula la decisión del motor de reglas. Las pruebas usan la llave del motor;
    los agentes no pueden (lo verifica test_arquitectura.py)."""
    def _decidir(op_id: str, tipo: str = "auto", regla: str = "prueba") -> Operacion:
        decision = Decision(decision=TipoDecision(tipo), regla_aplicada=regla, detalle="prueba")
        return aplicar_decision(op_id, decision, llave=LLAVE_MOTOR)

    return _decidir


@pytest.fixture
def poner_ejecutando(decidir):
    """Lleva una propuesta a 'ejecutando' por el camino legítimo."""
    def _poner(op_id: str) -> Operacion:
        decidir(op_id, "auto")
        return transicionar(op_id, "aprobada", "ejecutando")

    return _poner
