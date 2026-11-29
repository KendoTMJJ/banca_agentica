"""Cobros en cualquier moneda de Belo: dólares, la moneda local o la de otro país; y el belotag."""

from decimal import Decimal

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import backend.belo as paquete_belo
from backend.agentes.ejecutor import ejecutar_aprobadas
from backend.agentes.grafo import construir_grafo, iniciar_flujo
from backend.agentes.ingresos import EventoIngreso, proponer_operaciones_ingreso
from backend.api.ingresos import revisar_ingresos
from backend.belo import simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core import conciliaciones
from backend.core.decision import decidir_operacion, tope_conversion_actual
from backend.core.ingresos import SIN_NOMBRE, obtener_ingreso, registrar_ingreso
from backend.core.modelos import (
    EstadoOperacion,
    Moneda,
    Reglas,
    ReglasPagos,
    Saldo,
    TipoOperacion,
)
from backend.core.operaciones import listar_operaciones, obtener_operacion
from backend.core.reglas import guardar_reglas
from backend.core.verificacion import verificar_una

E = EstadoOperacion


def evento(monto="100000", moneda="COP") -> EventoIngreso:
    return EventoIngreso(tipo="ingreso", ingreso_id="ing-1", cliente="x", monto=Decimal(monto), moneda=moneda)


def saldos(**por_moneda) -> list[Saldo]:
    return [Saldo(cuenta=f"cuenta_{m.lower()}", moneda=m, disponible=Decimal(v)) for m, v in por_moneda.items()]


def reglas_en(moneda_local: str) -> Reglas:
    return Reglas(moneda_local=moneda_local, pagos=ReglasPagos(comercios_permitidos=[], gastos_fijos=[]))


# ---------------------------------------------------------------- qué propone el agente


def test_un_cobro_en_la_moneda_local_aparta_impuestos_y_no_convierte():
    p = proponer_operaciones_ingreso(evento("100000", "COP"), reglas_en("COP"), saldos(COP="100000"), "h",
                                     tope_conversion_usd=Decimal(50), tasa_usd_local=Decimal(3441))
    [impuestos] = p.operaciones
    assert (impuestos.tipo, impuestos.moneda, impuestos.monto, impuestos.origen) == (
        TipoOperacion.SEPARAR_IMPUESTOS, Moneda.COP, Decimal("20000.00"), "cuenta_cop")
    assert p.avisos == []


def test_un_cobro_en_otra_moneda_local_no_se_convierte_y_se_avisa():
    p = proponer_operaciones_ingreso(evento("50000", "ARS"), reglas_en("COP"), saldos(ARS="50000"), "h")
    assert [op.tipo for op in p.operaciones] == [TipoOperacion.SEPARAR_IMPUESTOS]
    assert any("Belo solo convierte desde dólares" in a for a in p.avisos)


def test_un_cobro_en_usdc_se_convierte_desde_su_cuenta():
    p = proponer_operaciones_ingreso(evento("100", "USDC"), Reglas(), saldos(USDC="100", ARS="0"), "h",
                                     tope_conversion_usd=Decimal(40), tasa_usd_local=Decimal(1150))
    conversion = next(op for op in p.operaciones if op.tipo == TipoOperacion.CONVERSION)
    assert (conversion.moneda, conversion.origen, conversion.monto) == (Moneda.USDC, "cuenta_usdc", Decimal(40))


# ---------------------------------------------------------------- núcleo


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setenv("PERMITIR_COTIZACION_RESPALDO", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


def test_usdc_cotiza_como_dolar_para_el_tope(belo):
    tope = tope_conversion_actual(Reglas(), [Saldo(**s) for s in belo.obtener_saldos()], belo, moneda_origen=Moneda.USDC)
    assert tope.tasa is not None and tope.tasa > 0


def test_el_motor_bloquea_convertir_desde_una_moneda_local(belo, crear_operacion):
    op = crear_operacion(tipo="conversion", monto=Decimal("1000.00"), moneda="ARS", moneda_destino="COP",
                         origen="cuenta_ars", destino="cuenta_cop", motivo="convertir pesos")
    final = decidir_operacion(op.id, belo=belo)
    assert final.estado == E.BLOQUEADA and final.regla_aplicada == "conversion.origen"


def test_de_punta_a_punta_un_cobro_en_pesos_colombianos(belo):
    guardar_reglas(reglas_en("COP"))
    belo.simular_deposito("100000", "COP")
    ingreso = registrar_ingreso("100000", "COP", "Estudio Norte")
    iniciar_flujo({"tipo": "ingreso", "ingreso_id": ingreso.id, "cliente": ingreso.cliente, "monto": "100000",
                   "moneda": "COP"}, construir_grafo(InMemorySaver(), usar_llm_del_entorno=False))
    [impuestos] = [op for op in listar_operaciones(limite=50) if op.tipo == TipoOperacion.SEPARAR_IMPUESTOS]
    assert (impuestos.moneda, impuestos.monto) == (Moneda.COP, Decimal("20000.00"))
    assert not [op for op in listar_operaciones(limite=50) if op.tipo == TipoOperacion.CONVERSION]


# ---------------------------------------------------------------- alcancía en otra moneda


class BeloConAlcanciaEnPesos:
    """Las alcancías reales del equipo están en COP; el cobro llegó en dólares."""

    def __init__(self):
        self.saldo = Decimal(2)

    def obtener_alcancias(self, moneda=None):
        return [{"id": "9", "nombre": "Impuestos", "moneda": "COP", "saldo": str(self.saldo), "rendimiento": "14.24%"}]

    def obtener_cotizacion(self, de, a):
        return {"tasa": "3441.24", "fuente": "api"}


def test_impuestos_en_dolares_a_una_alcancia_en_pesos(crear_operacion, decidir):
    belo = BeloConAlcanciaEnPesos()
    op = crear_operacion(tipo="separar_impuestos", monto=Decimal("20.00"), moneda="USD", destino="9", ingreso_id="ing-1")
    decidir(op.id, "auto")

    assert ejecutar_aprobadas([op.id], belo) == []
    instruccion = obtener_operacion(op.id).resultado["instruccion"]
    assert (instruccion["monto"], instruccion["moneda"]) == ("68825", "COP")          # 20 × 3441,24, hacia arriba
    assert (instruccion["monto_original"], instruccion["moneda_original"]) == ("20.00", "USD")
    assert "≈ 20.00 USD" in instruccion["texto"]

    belo.saldo += Decimal(68825)                                                    # la persona lo mueve
    assert verificar_una(op.id, belo).estado == E.EJECUTADA


def test_sin_cotizacion_entre_dos_monedas_locales_queda_aprobada_con_aviso(crear_operacion, decidir):
    belo = BeloConAlcanciaEnPesos()
    op = crear_operacion(tipo="separar_impuestos", monto=Decimal("1000.00"), moneda="ARS", origen="cuenta_ars",
                         destino="9", ingreso_id="ing-1")
    decidir(op.id, "auto")
    avisos = ejecutar_aprobadas([op.id], belo)
    assert obtener_operacion(op.id).estado == E.APROBADA
    assert any("no tengo cotización ARS-COP" in a for a in avisos)


# ---------------------------------------------------------------- quién pagó: el belotag


class BeloConDepositos:
    def __init__(self, movimientos):
        self.movimientos = movimientos

    def obtener_movimientos(self, desde=None, tipo=None, limite=50):
        return self.movimientos


class FlujoFalso:
    provisional = False

    def iniciar(self, evento):
        return f"ingreso_{evento['ingreso_id']}"


def deposito(id_, contraparte=None, belotag=None, moneda="COP", monto="5000"):
    return {"id": id_, "tipo": "deposito", "estado": "completada", "moneda": moneda, "monto": monto,
            "fecha": "2026-11-28T10:00:00Z", "entrante": True, "codigo_belo": "COLt",
            "contraparte": contraparte, "contraparte_belotag": belotag}


def test_el_belotag_reconoce_al_mismo_cliente_aunque_no_venga_el_nombre(monkeypatch):
    monkeypatch.setattr("backend.api.ingresos._sugerir_cliente", lambda ingreso, belo: None)
    r = revisar_ingresos(BeloConDepositos([deposito("d1", "Estudio Norte", "$estudionorte")]), FlujoFalso())
    assert obtener_ingreso(r.nuevos[0].ingreso_id).cliente == "Estudio Norte"

    r = revisar_ingresos(BeloConDepositos([deposito("d2", None, "$estudionorte")]), FlujoFalso())
    assert obtener_ingreso(r.nuevos[0].ingreso_id).cliente == "Estudio Norte"   # sin nombre, pero ya lo conoce

    r = revisar_ingresos(BeloConDepositos([deposito("d3")]), FlujoFalso())
    assert obtener_ingreso(r.nuevos[0].ingreso_id).cliente == SIN_NOMBRE        # recarga sin datos: se concilia


def test_confirmar_un_cobro_con_belotag_enseña_ese_belotag(monkeypatch):
    monkeypatch.setattr("backend.api.ingresos._sugerir_cliente", lambda ingreso, belo: None)
    r = revisar_ingresos(BeloConDepositos([deposito("d1", None, "$tallersur")]), FlujoFalso())
    ingreso_id = r.nuevos[0].ingreso_id
    assert obtener_ingreso(ingreso_id).cliente == SIN_NOMBRE
    conciliaciones.confirmar(ingreso_id, "Taller Sur")
    assert conciliaciones.cliente_por_belotag("$tallersur") == "Taller Sur"
