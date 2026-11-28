"""Mandato y sobre de seguridad: margen para los agentes, límites infranqueables.

El ahorro ya no es un rango del mandato: el agente de reparto propone repartir lo que sobra y el
motor verifica que no supere el sobrante (ver test_reglas.py)."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from backend.core.db import conexion
from backend.core.decision import aprobar_operacion, decidir_operacion
from backend.core.ingresos import registrar_ingreso
from backend.core.modelos import (
    EstadoOperacion,
    Ingreso,
    Operacion,
    Reglas,
    Saldo,
    TipoDecision,
)
from backend.core.reglas import (
    ContextoEvaluacion,
    calcular_pagos_automaticos_hoy,
    evaluar,
    guardar_reglas,
    obtener_reglas,
)

COTIZACIONES = {"USD-ARS": Decimal(1150)}
INGRESO = Ingreso(monto=Decimal(1000), moneda="USD", cliente="Estudio Norte")
SALDOS = [
    Saldo(cuenta="cuenta_usd", moneda="USD", disponible=Decimal("1150.00")),
    Saldo(cuenta="cuenta_ars", moneda="ARS", disponible=Decimal("500000.00")),
]
REGLAS_LIBRERIA = Reglas.model_validate(
    {"pagos": {"comercios_permitidos": [*Reglas().pagos.comercios_permitidos, "libreria"]}}
)


def op(**cambios) -> Operacion:
    datos = {"thread_id": "t", "agente": "pagos", "tipo": "pago", "monto": Decimal(10), "moneda": "USD",
             "origen": "cuenta_usd", "destino": "comercio:libreria", "motivo": "x", **cambios}
    return Operacion(**datos)


def ahorro(monto) -> Operacion:
    return op(agente="reparto", tipo="ahorro_rendimiento", monto=Decimal(monto), destino="2")


def impuestos(monto="200") -> Operacion:
    return op(agente="ingresos", tipo="separar_impuestos", monto=Decimal(monto), destino="1")


def decidir(operacion, reglas=REGLAS_LIBRERIA, saldos=SALDOS, **contexto):
    base = {"cotizaciones": COTIZACIONES, "ingreso": INGRESO, **contexto}
    return evaluar(operacion, reglas, saldos, ContextoEvaluacion(**base))


# ---------------------------------------------------------------- modelos


def test_valores_por_defecto_del_mandato():
    r = Reglas()
    assert r.ingresos.porcentaje_impuestos == Decimal(20)
    assert not hasattr(r.ingresos, "porcentaje_ahorro")   # el ahorro lo propone el agente de reparto
    assert r.seguridad.colchon("USD") == Decimal(100)
    assert r.seguridad.colchon("ARS") is None
    assert r.seguridad.tope_diario_automatico.monto == Decimal(300)
    assert r.pagos.gasto_fijo("alquiler").prioridad == 1


def test_reglas_con_el_ahorro_viejo_cargan_sin_el():
    viejas = Reglas.model_validate({"ingresos": {"porcentaje_impuestos": "15", "porcentaje_ahorro": "15",
                                                 "ahorro_minimo": "10", "ahorro_maximo": "25"}})
    assert viejas.ingresos.porcentaje_impuestos == Decimal(15)
    assert "porcentaje_ahorro" not in viejas.model_dump()["ingresos"]


def test_reglas_guardadas_sin_seguridad_cargan_con_valores_por_defecto():
    datos = json.loads(Reglas().model_dump_json())
    datos.pop("seguridad")
    datos["ingresos"] = {"porcentaje_impuestos": "20", "porcentaje_ahorro": "10", "destino_ahorro": "rendimiento_usdc"}
    with conexion() as con:
        con.execute("INSERT INTO reglas (id, datos_json) VALUES (1, ?)", (json.dumps(datos),))
    cargadas = obtener_reglas()
    assert cargadas.seguridad.colchon("USD") == Decimal(100)
    assert cargadas.ingresos.alcancia_ahorro == "2"


@pytest.mark.parametrize("ingresos", [{"porcentaje_impuestos": "-1"}, {"porcentaje_impuestos": "101"}])
def test_impuestos_fuera_de_0_a_100_se_rechazan(ingresos):
    with pytest.raises(ValueError):
        Reglas.model_validate({"ingresos": ingresos})


def test_un_solo_colchon_por_moneda():
    with pytest.raises(ValueError):
        Reglas.model_validate({"seguridad": {"saldo_minimo": [
            {"monto": "100", "moneda": "USD"}, {"monto": "50", "moneda": "USD"}]}})


@pytest.mark.parametrize("prioridad", [0, 6])
def test_prioridad_entre_1_y_5(prioridad):
    with pytest.raises(ValueError):
        Reglas.model_validate({"pagos": {"gastos_fijos": [
            {"comercio": "internet", "monto": "10", "moneda": "USD", "prioridad": prioridad}]}})


# ---------------------------------------------------------------- ahorro: como máximo el sobrante

# Ingreso 1.000 − impuestos 200 = 800. Cuenta: 1.150 − gastos en USD 32,98 − colchón 100 = 1.017,02.
# Los gastos en ARS (405.000) ya los cubren los 500.000 ARS. Sobrante = 800.


@pytest.mark.parametrize("monto", ["0.01", "350.00", "800.00"])
def test_ahorro_dentro_del_sobrante_es_auto(monto):
    d = decidir(ahorro(monto))
    assert (d.decision, d.regla_aplicada) == (TipoDecision.AUTO, "reparto.dentro_del_sobrante")


@pytest.mark.parametrize("monto", ["800.01", "1000.00"])
def test_ahorro_que_supera_el_sobrante_pide_aprobacion(monto):
    d = decidir(ahorro(monto))
    assert (d.decision, d.regla_aplicada) == (TipoDecision.REQUIERE_APROBACION, "reparto.supera_el_sobrante")


def test_impuestos_siguen_siendo_exactos():
    impuestos = op(agente="ingresos", tipo="separar_impuestos", monto=Decimal(210), destino="1")
    assert decidir(impuestos).decision == TipoDecision.REQUIERE_APROBACION


# ---------------------------------------------------------------- colchón


def test_colchon_frena_lo_que_dejaria_la_cuenta_bajo_el_minimo():
    # 1.150 − 900 en curso − 200 = 50 < 100
    d = decidir(impuestos(), salidas_en_curso={"cuenta_usd": Decimal(900)})
    assert (d.decision, d.regla_aplicada) == (TipoDecision.REQUIERE_APROBACION, "seguridad.colchon")


def test_colchon_justo_en_el_minimo_pasa():
    # 1.150 − 850 − 200 = 100 = mínimo
    assert decidir(impuestos(), salidas_en_curso={"cuenta_usd": Decimal(850)}).decision == TipoDecision.AUTO


def test_colchon_no_aplica_a_monedas_sin_minimo():
    pago_ars = op(monto=Decimal(10000), moneda="ARS", origen="cuenta_ars")
    assert decidir(pago_ars, salidas_en_curso={"cuenta_ars": Decimal(489999)}).decision == TipoDecision.AUTO


def test_colchon_no_aplica_a_congelar_tarjeta():
    congelar = op(agente="riesgo", tipo="congelar_tarjeta", monto=Decimal(1), origen="tj_01", destino="tarjeta:tj_01")
    d = decidir(congelar, saldos=[Saldo(cuenta="cuenta_usd", moneda="USD", disponible=Decimal(1))])
    assert d.decision == TipoDecision.AUTO


def test_el_sobre_nunca_relaja_una_decision():
    bloqueada = op(destino="comercio:casino")
    assert decidir(bloqueada, salidas_en_curso={"cuenta_usd": Decimal(0)}).decision == TipoDecision.BLOQUEADA


# ---------------------------------------------------------------- tope diario


def test_tope_diario_frena_el_pago_que_lo_superaria():
    d = decidir(op(monto=Decimal(10)), pagos_automaticos_hoy=Decimal(295))
    assert (d.decision, d.regla_aplicada) == (TipoDecision.REQUIERE_APROBACION, "seguridad.tope_diario")


def test_tope_diario_deja_pasar_lo_que_entra():
    assert decidir(op(monto=Decimal(10)), pagos_automaticos_hoy=Decimal(290)).decision == TipoDecision.AUTO


def test_tope_diario_no_aplica_a_movimientos_entre_cuentas_propias():
    assert decidir(ahorro(150), pagos_automaticos_hoy=Decimal(1000)).decision == TipoDecision.AUTO


# ---------------------------------------------------------------- con la base de datos


class Belo:
    def __init__(self, usd="1150.00", ars="80000.00", tasa="1729.00"):
        self.usd, self.ars, self.tasa = usd, ars, tasa

    def obtener_saldos(self):
        return [{"cuenta": "cuenta_usd", "moneda": "USD", "disponible": self.usd},
                {"cuenta": "cuenta_ars", "moneda": "ARS", "disponible": self.ars}]

    def obtener_cotizacion(self, de, a):
        return {"tasa": self.tasa, "fuente": "api"}


def test_anti_drenaje_con_pagos_chicos_reales(crear_operacion):
    """El ataque de los pagos chicos: el tope diario corta antes que el presupuesto."""
    guardar_reglas(REGLAS_LIBRERIA)
    estados = [
        decidir_operacion(crear_operacion(agente="pagos", tipo="pago", monto=Decimal(45),
                                          destino="comercio:libreria").id, belo=Belo(usd="99999")).regla_aplicada
        for _ in range(8)
    ]
    assert estados[:6] == ["pagos.dentro_de_limites"] * 6      # 6 × 45 = 270
    assert estados[6] == "seguridad.tope_diario"               # 315 > 300


def test_lo_que_aprueba_la_persona_no_cuenta_para_el_tope(crear_operacion):
    guardar_reglas(REGLAS_LIBRERIA)
    grande = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(60), destino="comercio:libreria")
    decidir_operacion(grande.id, belo=Belo())  # supera el límite de 50: pide aprobación
    aprobar_operacion(grande.id, aprobado_por="valentina")
    assert calcular_pagos_automaticos_hoy(obtener_reglas(), COTIZACIONES) == 0


def test_pagos_de_otro_dia_no_cuentan(crear_operacion):
    guardar_reglas(REGLAS_LIBRERIA)
    decidir_operacion(crear_operacion(agente="pagos", tipo="pago", monto=Decimal(45),
                                      destino="comercio:libreria").id, belo=Belo())
    manana = datetime.now(UTC) + timedelta(days=1)
    assert calcular_pagos_automaticos_hoy(obtener_reglas(), COTIZACIONES) == Decimal(45)
    assert calcular_pagos_automaticos_hoy(obtener_reglas(), COTIZACIONES, referencia=manana) == 0


def test_el_sobrante_cuenta_lo_aprobado_que_aun_no_se_ejecuto(crear_operacion):
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    belo = Belo(usd="400.00", ars="500000.00")
    impuestos_op = crear_operacion(ingreso_id=ingreso.id)  # 200 → quedan 200
    assert decidir_operacion(impuestos_op.id, belo=belo).estado == EstadoOperacion.APROBADA
    # 400 − 200 en curso − 32,98 de gastos en USD − 100 de colchón = 67,02 de sobrante
    ahorro_op = crear_operacion(agente="reparto", tipo="ahorro_rendimiento", monto=Decimal(150), destino="2",
                                ingreso_id=ingreso.id)
    final = decidir_operacion(ahorro_op.id, belo=belo)
    assert (final.estado, final.regla_aplicada) == (EstadoOperacion.REQUIERE_APROBACION, "reparto.supera_el_sobrante")


def test_escenario_de_la_demo_deja_margen_al_planificador(crear_operacion):
    """Ingreso de 1.000 USD con cotización real: el plan sale solo, salvo el alquiler; al final,
    el reparto del sobrante sale solo hasta lo que sobró."""
    ingreso = registrar_ingreso("1000", "USD", "Estudio Norte")
    belo = Belo()  # 1.150 USD y 80.000 ARS tras el ingreso; 1.729 ARS/USD
    plan = [
        {"tipo": "separar_impuestos", "monto": Decimal(200), "destino": "1"},
        {"tipo": "conversion", "monto": Decimal("187.97"), "moneda_destino": "ARS", "destino": "cuenta_ars"},
    ]
    decisiones = [decidir_operacion(crear_operacion(ingreso_id=ingreso.id, **p).id, belo=belo).regla_aplicada
                  for p in plan]
    assert decisiones == ["ingresos.porcentaje_impuestos", "conversion.gastos_fijos"]

    pagos = {"streaming_plus": ("9.99", "USD"), "adobe": ("22.99", "USD"),
             "internet": ("25000", "ARS"), "gimnasio": ("30000", "ARS"), "alquiler": ("350000", "ARS")}
    resultados = {}
    for comercio, (monto, moneda) in pagos.items():
        origen = "cuenta_ars" if moneda == "ARS" else "cuenta_usd"
        p = crear_operacion(agente="pagos", tipo="pago", monto=Decimal(monto), moneda=moneda, origen=origen,
                            destino=f"comercio:{comercio}")
        resultados[comercio] = decidir_operacion(p.id, belo=Belo(ars="405000.00")).estado
    assert resultados.pop("alquiler") == EstadoOperacion.REQUIERE_APROBACION
    assert set(resultados.values()) == {EstadoOperacion.APROBADA}

    # Reparto: 1.000 − 200 − 187,97 = 612,03 de este ingreso (la cuenta deja más margen). Un ahorro
    # por ingreso (clave de idempotencia): se prueba el límite exacto; pasarse lo cubre test_reglas.
    ahorro_op = crear_operacion(agente="reparto", tipo="ahorro_rendimiento", monto=Decimal("612.03"),
                                destino="2", ingreso_id=ingreso.id)
    assert decidir_operacion(ahorro_op.id, belo=belo).regla_aplicada == "reparto.dentro_del_sobrante"


# ---------------------------------------------------------------- auditoría: cuentas protegidas y saldo comprometido

SALDOS_CON_RESERVA = [  # con 80.000 ARS, esa conversión saldría sola si no fuera por la protección
    Saldo(cuenta="cuenta_usd", moneda="USD", disponible=Decimal("1150.00")),
    Saldo(cuenta="cuenta_ars", moneda="ARS", disponible=Decimal("80000.00")),
    Saldo(cuenta="reserva_impuestos", moneda="USD", disponible=Decimal(2000)),
]


@pytest.mark.parametrize("cambios", [
    {"monto": Decimal("9.99"), "destino": "comercio:streaming_plus"},
    {"agente": "ingresos", "tipo": "conversion", "monto": Decimal(150), "moneda_destino": "ARS",
     "destino": "cuenta_ars"},
    {"agente": "ingresos", "tipo": "ahorro_rendimiento", "monto": Decimal(150), "destino": "2"},
])
def test_la_reserva_de_impuestos_nunca_se_usa_sola(cambios):
    d = decidir(op(origen="reserva_impuestos", **cambios), reglas=Reglas(), saldos=SALDOS_CON_RESERVA)
    assert (d.decision, d.regla_aplicada) == (TipoDecision.REQUIERE_APROBACION, "seguridad.cuenta_protegida")


def test_pago_en_moneda_sin_colchon_no_supera_lo_comprometido():
    pago = op(monto=Decimal(25000), moneda="ARS", origen="cuenta_ars", destino="comercio:internet")
    saldos = [Saldo(cuenta="cuenta_ars", moneda="ARS", disponible=Decimal(80000))]
    d = decidir(pago, reglas=Reglas(), saldos=saldos, salidas_en_curso={"cuenta_ars": Decimal(70000)})
    assert (d.decision, d.regla_aplicada) == (TipoDecision.REQUIERE_APROBACION, "seguridad.saldo_comprometido")
