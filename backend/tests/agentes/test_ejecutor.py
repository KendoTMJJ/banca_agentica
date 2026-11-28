"""Pruebas del ejecutor con el simulador de Belo (la misma interfaz que el MCP real).

Cada prueba lleva la operación a ``aprobada`` por el camino legítimo (la decisión del motor, con
la llave que solo tienen las pruebas) y verifica qué le llegó a Belo, contando en el simulador.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

import backend.belo as paquete_belo
from backend.agentes.ejecutor import ejecutar_aprobadas, instruccion_alcancia
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core.bitacora import listar_eventos
from backend.core.modelos import EstadoOperacion, Reglas
from backend.core.operaciones import obtener_operacion
from backend.core.reglas import guardar_reglas

E = EstadoOperacion


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")      # tasa de respaldo, sin red
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado(reloj=lambda: datetime(2026, 11, 28, 12, 0, tzinfo=UTC))
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


@pytest.fixture
def aprobada(crear_operacion, decidir):
    def _crear(**datos):
        op = crear_operacion(**datos)
        decidir(op.id, "auto")
        return op

    return _crear


def transacciones(cliente) -> list[dict]:
    return list(cliente._estado["transacciones"].values())


def avisos_de(op_id) -> list[str]:
    return [e.mensaje for e in listar_eventos(operacion_id=op_id) if e.tipo == "aviso"]


def conversion(aprobada):
    return aprobada(tipo="conversion", monto=Decimal("100.00"), moneda="USD", moneda_destino="ARS",
                    origen="cuenta_usd", destino="cuenta_ars", ingreso_id="ing-1", motivo="convierto")


def pago(aprobada, comercio="internet", monto="25000.00"):
    return aprobada(tipo="pago", agente="pagos", monto=Decimal(monto), moneda="ARS",
                    origen="cuenta_ars", destino=f"comercio:{comercio}", motivo="pago")


def impuestos(aprobada, alcancia="1"):
    return aprobada(tipo="separar_impuestos", monto=Decimal("20.00"), moneda="USD",
                    origen="cuenta_usd", destino=alcancia, ingreso_id="ing-1", motivo="20%")


# ---------------------------------------------------------------- conversión y pago: cotizar → confirmar


def test_la_conversion_se_cotiza_y_se_confirma_y_espera_la_aprobacion_en_belo(belo, aprobada):
    op = conversion(aprobada)

    assert ejecutar_aprobadas([op.id], belo) == []

    final = obtener_operacion(op.id)
    assert final.estado == E.ESPERANDO_CONFIRMACION
    [tx] = transacciones(belo)
    assert (tx["tipo"], tx["moneda"], tx["monto"], tx["moneda_destino"]) == ("conversion", "USD", "100.00", "ARS")
    assert tx["estado"] == "esperando_aprobacion" and tx["link"]
    assert belo._estado["cuentas"]["USD"] == "150.00"          # nada se movió sin la persona


def test_el_pago_va_al_destino_del_gasto_fijo_del_mandato(belo, aprobada):
    op = pago(aprobada)

    ejecutar_aprobadas([op.id], belo)

    assert obtener_operacion(op.id).estado == E.ESPERANDO_CONFIRMACION
    [tx] = transacciones(belo)
    gasto = Reglas().pagos.gasto_fijo("internet")
    assert (tx["tipo"], tx["destino"], tx["tipo_destino"]) == ("transferencia", gasto.destino.direccion,
                                                               gasto.destino.tipo)
    assert (tx["monto"], tx["moneda"]) == ("25000.00", "ARS")


def test_reejecutar_no_vuelve_a_cotizar_ni_a_confirmar(belo, aprobada):
    op = pago(aprobada)

    ejecutar_aprobadas([op.id], belo)
    ejecutar_aprobadas([op.id, op.id], belo)

    assert len(transacciones(belo)) == 1


def test_si_belo_cotiza_otra_cosa_no_se_confirma(belo, aprobada):
    class BeloQueCambiaElMonto:
        def __init__(self, real):
            self.real, self.confirmadas = real, 0

        def cotizar_transferencia(self, destino, tipo_destino, monto, moneda):
            return {**self.real.cotizar_transferencia(destino, tipo_destino, monto, moneda), "monto": "99999.00"}

        def confirmar_operacion(self, *args):
            self.confirmadas += 1
            return self.real.confirmar_operacion(*args)

    raro = BeloQueCambiaElMonto(belo)
    op = pago(aprobada)

    avisos = ejecutar_aprobadas([op.id], raro)

    assert raro.confirmadas == 0
    assert obtener_operacion(op.id).estado == E.FALLIDA
    assert any("cotizacion_distinta" in a for a in avisos)


def test_un_timeout_al_confirmar_queda_por_verificar_y_no_se_reintenta(belo, aprobada):
    op = conversion(aprobada)
    belo.configurar_fallas("timeout_despues")

    avisos = ejecutar_aprobadas([op.id], belo)
    ejecutar_aprobadas([op.id], belo)                          # reanudar: no la vuelve a mandar

    assert obtener_operacion(op.id).estado == E.DESCONOCIDA
    assert len(transacciones(belo)) == 1
    assert any("queda por verificar" in a for a in avisos)


# ---------------------------------------------------------------- impuestos y ahorro: instrucción para la persona


def test_los_impuestos_no_llaman_a_belo_y_esperan_a_la_persona(belo, aprobada):
    op = impuestos(aprobada)

    assert ejecutar_aprobadas([op.id], belo) == []

    final = obtener_operacion(op.id)
    assert final.estado == E.ESPERANDO_PERSONA
    assert transacciones(belo) == []
    instruccion = final.resultado["instruccion"]
    assert instruccion["alcancia_id"] == "1" and instruccion["alcancia_nombre"] == "Impuestos"
    assert (instruccion["monto"], instruccion["moneda"], instruccion["saldo_antes"]) == ("20.00", "USD", "0.00")
    assert "Mové 20.00 USD" in instruccion["texto"]


def test_la_instruccion_guarda_el_saldo_que_tenia_la_alcancia(crear_operacion):
    op = crear_operacion(tipo="ahorro_rendimiento", destino="2", ingreso_id="ing-1")
    alcancia = {"id": "2", "nombre": "Ahorro", "moneda": "USD", "saldo": "500.00"}
    assert instruccion_alcancia(op, alcancia)["saldo_antes"] == "500.00"


def test_una_alcancia_que_no_existe_deja_la_operacion_aprobada_con_aviso(belo, aprobada):
    op = impuestos(aprobada, alcancia="no-existe")

    avisos = ejecutar_aprobadas([op.id], belo)

    assert obtener_operacion(op.id).estado == E.APROBADA
    assert any("no-existe" in a for a in avisos)
    assert any("sigue aprobada" in a for a in avisos_de(op.id))


# ---------------------------------------------------------------- lo que no se puede ejecutar


def test_un_pago_sin_destino_sigue_aprobado_y_no_llega_a_belo(belo, aprobada):
    reglas = Reglas()
    reglas.pagos.gasto_fijo("internet").destino = None
    guardar_reglas(Reglas.model_validate(reglas.model_dump()))
    op = pago(aprobada)

    avisos = ejecutar_aprobadas([op.id], belo)

    assert obtener_operacion(op.id).estado == E.APROBADA
    assert transacciones(belo) == []
    assert any("falta el destino" in a for a in avisos)


def test_congelar_tarjeta_no_existe_en_belo_y_no_se_toca(belo, aprobada):
    op = aprobada(tipo="congelar_tarjeta", agente="riesgo", monto=Decimal("1.00"), moneda="USD",
                  origen="cuenta_usd", destino="tarjeta:tj_01", motivo="cobro raro")

    avisos = ejecutar_aprobadas([op.id], belo)

    assert obtener_operacion(op.id).estado == E.APROBADA
    assert any("congelar_tarjeta" in a for a in avisos)


def test_no_toca_lo_que_no_esta_aprobado(belo, crear_operacion):
    op = crear_operacion(tipo="pago", agente="pagos", monto=Decimal("9.99"), moneda="USD",
                         origen="cuenta_usd", destino="comercio:streaming_plus")

    assert ejecutar_aprobadas([op.id], belo) == []
    assert obtener_operacion(op.id).estado == E.PROPUESTA
    assert transacciones(belo) == []


def test_un_error_inesperado_en_una_operacion_no_frena_las_demas(belo, aprobada):
    class BeloRoto:
        def __init__(self, real):
            self.real = real

        def cotizar_conversion(self, *args):
            raise RuntimeError("se rompió algo")

        def cotizar_transferencia(self, *args):
            return self.real.cotizar_transferencia(*args)

        def confirmar_operacion(self, *args):
            return self.real.confirmar_operacion(*args)

    rota, buena = conversion(aprobada), pago(aprobada)

    avisos = ejecutar_aprobadas([rota.id, buena.id], BeloRoto(belo))

    assert any("RuntimeError" in a for a in avisos)
    assert obtener_operacion(buena.id).estado == E.ESPERANDO_CONFIRMACION