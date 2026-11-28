from decimal import Decimal

import pytest

from backend.core.db import configurar_bd, inicializar_bd
from backend.core.modelos import Operacion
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
