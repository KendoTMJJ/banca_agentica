"""El inspector de movimientos muestra la forma y nunca los datos de la persona."""

import json

import pytest

from backend.belo import inspeccionar

DEPOSITO = {
    "id": "tx-secreta-123",
    "type": "deposit",
    "status": "success",
    "currency": "USDT",
    "amount": "1000",
    "receipt": {"counterparty": {"name": "Estudio Norte SRL", "cvu": "0000003100099999999999",
                                 "addressType": "CVU"}},
    "metadata": {"address": "estudio.norte.pagos", "network": "TRON"},
    "tags": [{"label": "cliente"}],
}
TRANSFERENCIA_ENTRANTE = {
    "id": "tx-secreta-456", "type": "transfer", "status": "success", "currency": "USDT", "amount": "25",
    "direction": "incoming", "isIncoming": True,
    "receipt": {"counterparty": {"name": "Agencia Lumen", "belotag": "$agencialumen"}},
}
TRANSFERENCIA_SALIENTE = {"id": "tx-secreta-789", "type": "transfer", "status": "success", "currency": "COLt",
                          "amount": "-1", "metadata": {"address": "depto.palermo", "addressType": "ALIAS"}}
DATOS_PERSONALES = ("tx-secreta", "Estudio Norte", "0000003100099999999999", "estudio.norte.pagos",
                    "Agencia Lumen", "$agencialumen", "depto.palermo", "1000", "25")


def test_muestra_los_campos_y_los_codigos_pero_no_los_valores():
    resumen = inspeccionar.resumir([DEPOSITO, {**DEPOSITO, "receipt": {}}])
    campos = {c["campo"]: c for c in resumen["campos"]}

    assert campos["receipt.counterparty.cvu"]["en"] == 1
    assert campos["type"]["codigos"] == ["deposit"]
    assert campos["receipt.counterparty.addressType"]["codigos"] == ["CVU"]
    assert "receipt.counterparty.cvu" in resumen["posibles_identificadores_de_quien_paga"]
    assert "metadata.address" in resumen["posibles_identificadores_de_quien_paga"]
    texto = json.dumps(resumen, ensure_ascii=False)
    assert not any(dato in texto for dato in DATOS_PERSONALES)


def test_las_transferencias_dicen_si_entran_por_el_signo_y_los_campos_de_direccion():
    resumen = inspeccionar.resumir([TRANSFERENCIA_ENTRANTE, TRANSFERENCIA_SALIENTE])
    campos = {c["campo"]: c for c in resumen["campos"]}
    assert resumen["signos_del_monto"] == {"positivo": 1, "negativo": 1}
    assert campos["direction"]["codigos"] == ["incoming"] and campos["isIncoming"]["codigos"] == ["sí"]
    assert {"direction", "isIncoming"} <= set(resumen["posibles_campos_de_direccion"])
    assert "receipt.counterparty.belotag" in resumen["posibles_identificadores_de_quien_paga"]
    assert not any(dato in json.dumps(resumen, ensure_ascii=False) for dato in DATOS_PERSONALES)


def test_lo_que_imprime_tampoco_trae_datos(capsys):
    inspeccionar.imprimir(inspeccionar.resumir([DEPOSITO, TRANSFERENCIA_ENTRANTE]), "En la LISTA")
    salida = capsys.readouterr().out
    assert "receipt.counterparty.cvu" in salida and "Signo del monto: positivo 2" in salida
    assert not any(dato in salida for dato in DATOS_PERSONALES)


def test_reconoce_depositos_por_tipo_o_direccion():
    assert inspeccionar.es_deposito({"type": "deposit"})
    assert inspeccionar.es_deposito({"data": {"type": "transfer", "direction": "incoming"}})
    assert not inspeccionar.es_deposito({"type": "transfer", "direction": "out"})


def test_main_agrupa_por_tipo_y_solo_lee(monkeypatch, tmp_path, capsys):
    llamadas = []

    class BeloFalso:
        def _llamar(self, herramienta, argumentos=None, escritura=False):
            llamadas.append(herramienta)
            assert not escritura
            if herramienta == "belo_list_transactions":
                return {"data": [DEPOSITO, TRANSFERENCIA_ENTRANTE, TRANSFERENCIA_SALIENTE, {"type": "swap", "id": "otra"}]}
            return {**DEPOSITO, "detalle_extra": {"bank": "x"}}

        def cerrar(self):
            llamadas.append("cerrar")

    monkeypatch.setattr("backend.belo.mcp.ClienteBeloMCP", BeloFalso)
    monkeypatch.setattr(inspeccionar.config, "ruta_datos", lambda: tmp_path)
    inspeccionar.main()

    assert set(llamadas) == {"belo_list_transactions", "belo_get_transaction", "cerrar"}
    assert llamadas[-1] == "cerrar"
    guardado = json.loads((tmp_path / "inspeccion_movimientos.json").read_text(encoding="utf-8"))
    assert set(guardado["por_tipo"]) == {"deposit", "transfer", "swap"}
    assert guardado["por_tipo"]["transfer"]["lista"]["revisados"] == 2
    assert any(c["campo"] == "detalle_extra.bank" for c in guardado["por_tipo"]["deposit"]["detalle"]["campos"])
    salida = capsys.readouterr().out + json.dumps(guardado)
    assert "Movimientos leídos: 4 (por tipo: transfer 2, deposit 1, swap 1)" in salida
    assert not any(dato in salida for dato in DATOS_PERSONALES)


@pytest.mark.parametrize("valor,tipo", [(None, "nulo"), (True, "sí/no"), (3, "número"), ("", "texto vacío"),
                                        ("a", "texto"), ([1], "lista"), ({"a": 1}, "objeto")])
def test_tipos(valor, tipo):
    assert inspeccionar._tipo(valor) == tipo
