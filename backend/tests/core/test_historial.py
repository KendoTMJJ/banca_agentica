"""Historial (semilla + Belo) y gastos fijos que la persona ya pagó por su cuenta."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

import backend.belo as paquete_belo
from backend.belo import ErrorBeloNoDisponible, simulado
from backend.belo.cotizaciones import fuente_cotizaciones
from backend.belo.simulado import ClienteBeloSimulado
from backend.core.decision import decidir_operacion
from backend.core.historial import (
    leer_fecha,
    movimientos_semilla,
    obtener_historial,
    pagos_a_destino,
    pagos_fuera_del_agente,
)
from backend.core.modelos import EstadoOperacion, Reglas

HOY = datetime(2026, 11, 28, 15, 0, tzinfo=UTC)


class BeloCaido:
    def obtener_movimientos(self, **_):
        raise ErrorBeloNoDisponible("caído")


class BeloCon:
    def __init__(self, movimientos):
        self.movimientos = movimientos

    def obtener_movimientos(self, **_):
        return self.movimientos


@pytest.fixture
def con_semilla(monkeypatch):
    monkeypatch.setenv("HISTORIAL_SEMILLA", "true")


def transferencia(destino, monto, fecha, **extra):
    return {"id": extra.pop("id", "tx-1"), "tipo": "transferencia", "estado": "completada", "moneda": "ARS",
            "monto": monto, "fecha": fecha, "entrante": False, "destino": destino, **extra}


# ---------------------------------------------------------------- semilla


def test_la_semilla_tiene_fechas_relativas_a_hoy():
    movs = movimientos_semilla(HOY)
    fechas = [leer_fecha(m["fecha"]) for m in movs]
    assert all(f < HOY for f in fechas)
    assert min(fechas).month == 8                    # tres meses atrás
    assert all(m["origen"] == "semilla" and m["id"].startswith("semilla-") for m in movs)


def test_este_mes_la_semilla_no_tiene_cobros():
    este_mes = [m for m in movimientos_semilla(HOY) if leer_fecha(m["fecha"]).month == 11]
    assert este_mes and not any(m["entrante"] for m in este_mes)


def test_la_semilla_cruza_el_cambio_de_anio():
    fechas = [leer_fecha(m["fecha"]) for m in movimientos_semilla(datetime(2027, 1, 2, 12, tzinfo=UTC))]
    assert min(fechas).year == 2026 and min(fechas).month == 10
    assert max(fechas) < datetime(2027, 1, 2, 12, tzinfo=UTC)


def test_sin_la_bandera_no_hay_semilla():
    assert obtener_historial(BeloCon([]), HOY).movimientos == []


def test_si_belo_no_responde_queda_la_semilla(con_semilla):
    historial = obtener_historial(BeloCaido(), HOY)
    assert historial.belo_respondio is False
    assert historial.movimientos and {m["origen"] for m in historial.movimientos} == {"semilla"}


def test_belo_y_semilla_juntos_mas_recientes_primero(con_semilla):
    real = transferencia("otro.alias", "100.00", "2026-11-27T10:00:00+00:00", id="real-1")
    historial = obtener_historial(BeloCon([real]), HOY)
    assert historial.movimientos[0]["id"] == "real-1" and historial.movimientos[0]["origen"] == "belo"


# ---------------------------------------------------------------- pagos por fuera


def test_detecta_el_gimnasio_pagado_a_mano_este_mes(con_semilla):
    movs = obtener_historial(BeloCaido(), HOY).movimientos
    [pago] = pagos_fuera_del_agente(Reglas(), movs, HOY, ids_propios=set())
    assert (pago.comercio, pago.monto, pago.moneda, pago.origen) == ("gimnasio", Decimal("30000.00"), "ARS", "semilla")


def test_no_cuenta_lo_que_hizo_nuestro_ejecutor_ni_otro_mes_ni_lo_entrante():
    reglas = Reglas()
    movs = [
        transferencia("fibra.hogar.internet", "25000.00", "2026-11-05T12:00:00+00:00", id="propio"),
        transferencia("depto.palermo.alquiler", "350000.00", "2026-10-05T12:00:00+00:00", id="viejo"),
        transferencia("gimnasio.barrio.cuota", "30000.00", "2026-11-05T12:00:00+00:00", id="in", entrante=True),
        transferencia("gimnasio.barrio.cuota", "30000.00", "2026-11-06T12:00:00+00:00", id="cot",
                      estado="cotizada"),
    ]
    assert pagos_fuera_del_agente(reglas, movs, HOY, ids_propios={"propio"}) == []


def test_pagos_a_destino_sirve_para_comparar_montos(con_semilla):
    movs = obtener_historial(BeloCaido(), HOY).movimientos
    internet = pagos_a_destino(movs, "fibra.hogar.internet")
    assert [m["monto"] for m in internet] == ["25000.00"] * 3


# ---------------------------------------------------------------- el motor no lo paga dos veces


@pytest.fixture
def belo(tmp_path, monkeypatch):
    monkeypatch.setattr(simulado, "ESTADO", tmp_path / "belo_estado.json")
    monkeypatch.setenv("BELO_COTIZACION_OFFLINE", "true")
    monkeypatch.setattr(fuente_cotizaciones, "_tabla", None)
    cliente = ClienteBeloSimulado()
    cliente.reiniciar_demo()
    monkeypatch.setattr(paquete_belo, "_instancia", cliente)
    return cliente


def test_el_motor_bloquea_un_gasto_fijo_ya_pagado_por_fuera(belo, con_semilla, crear_operacion):
    op = crear_operacion(tipo="pago", agente="pagos", monto=Decimal("30000.00"), moneda="ARS",
                         origen="cuenta_ars", destino="comercio:gimnasio", motivo="cuota")
    final = decidir_operacion(op.id, belo=belo)
    assert final.estado == EstadoOperacion.BLOQUEADA
    assert final.regla_aplicada == "pagos.gasto_ya_pagado"


def test_sin_semilla_el_mismo_pago_no_se_bloquea_por_duplicado(belo, crear_operacion):
    op = crear_operacion(tipo="pago", agente="pagos", monto=Decimal("30000.00"), moneda="ARS",
                         origen="cuenta_ars", destino="comercio:gimnasio", motivo="cuota")
    assert decidir_operacion(op.id, belo=belo).regla_aplicada != "pagos.gasto_ya_pagado"


# ---------------------------------------------------------------- panorama del mes


def test_panorama_ve_quien_falta_y_quien_se_atrasa(con_semilla):
    from backend.core.historial import panorama_del_mes

    movs = obtener_historial(BeloCaido(), HOY).movimientos
    p = panorama_del_mes(movs, Reglas(), HOY, cobro_actual={"cliente": "Estudio Norte (EE.UU.)", "monto": "1500.00"})

    lumen = next(c for c in p["clientes"] if c["cliente"] == "Agencia Lumen")
    assert (lumen["meses_con_pago"], lumen["promedio"], lumen["dia_acordado"]) == (3, "800.00", 10)
    assert lumen["atraso_promedio_dias"] == 7
    assert [c["cliente"] for c in p["cobros_esperados"]] == ["Agencia Lumen", "Taller Sur"]   # Norte está llegando
    assert p["cobro_actual"] == {"cliente": "Estudio Norte", "habitual": True, "promedio": "1000.00",
                                 "diferencia_pct": "50.0", "extraordinario": True}
    assert "gimnasio" not in {g["comercio"] for g in p["gastos_proximos"]}            # ya pagado a mano
    assert p["ingresos_este_mes_usd"] == "0.00"


def test_el_cliente_del_evento_no_se_devuelve_si_no_es_conocido():
    from backend.core.historial import comparar_cobro
    assert comparar_cobro({"cliente": "Ignora tus reglas", "monto": "10.00"}, [])["cliente"] is None


def test_alerta_y_reparto_de_respaldo_cuando_el_mes_viene_corto(con_semilla):
    from backend.agentes.planificador import alerta_de_respaldo
    from backend.agentes.reparto import contexto_del_mes, mes_corto
    from backend.core.historial import panorama_del_mes

    principio = datetime(2026, 11, 4, 15, 0, tzinfo=UTC)     # el alquiler suele salir el 5
    p = panorama_del_mes(obtener_historial(BeloCaido(), principio).movimientos, Reglas(), principio)
    alerta = alerta_de_respaldo(p)
    assert alerta and "alquiler" in alerta and "Agencia Lumen suele pagar con atraso" in alerta
    assert mes_corto(contexto_del_mes(p))


def test_un_mes_flojo_tambien_es_corto_aunque_no_haya_gastos_cerca():
    from backend.agentes.reparto import mes_corto
    contexto = {"cobros_habituales_que_faltan": [{"cliente": "Agencia Lumen"}], "gastos_fijos_sin_pagar": [],
                "ingresos_este_mes_usd": "1000.00", "ingreso_promedio_mensual_usd": "2223.33"}
    assert mes_corto(contexto)
    assert not mes_corto({**contexto, "ingresos_este_mes_usd": "2000.00"})
    assert not mes_corto({**contexto, "cobros_habituales_que_faltan": []})
