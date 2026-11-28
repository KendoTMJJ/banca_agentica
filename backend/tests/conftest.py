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
            "destino": "reserva_impuestos",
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
