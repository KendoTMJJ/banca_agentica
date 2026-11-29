"""El inspector de depósitos muestra la forma y nunca los datos de la persona."""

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
DATOS_PERSONALES = ("tx-secreta-123", "Estudio Norte", "0000003100099999999999", "estudio.norte.pagos", "1000")


def test_muestra_los_campos_y_los_codigos_pero_no_los_valores():
    resumen = inspeccionar.resumir([DEPOSITO, {**DEPOSITO, "receipt": {}}])
    campos = {c["campo"]: c for c in resumen["campos"]}

    assert campos["receipt.counterparty.cvu"]["en_depositos"] == 1
    assert campos["type"]["codigos"] == ["deposit"]
    assert campos["receipt.counterparty.addressType"]["codigos"] == ["CVU"]
    assert "receipt.counterparty.cvu" in resumen["posibles_identificadores_de_quien_paga"]
    assert "metadata.address" in resumen["posibles_identificadores_de_quien_paga"]
    texto = json.dumps(resumen, ensure_ascii=False)
    assert not any(dato in texto for dato in DATOS_PERSONALES)


def test_lo_que_imprime_tampoco_trae_datos(capsys):
    inspeccionar.imprimir(inspeccionar.resumir([DEPOSITO]))
    salida = capsys.readouterr().out
    assert "receipt.counterparty.cvu" in salida
    assert not any(dato in salida for dato in DATOS_PERSONALES)


def test_reconoce_depositos_por_tipo_o_direccion():
    assert inspeccionar.es_deposito({"type": "deposit"})
    assert inspeccionar.es_deposito({"data": {"type": "transfer", "direction": "incoming"}})
    assert not inspeccionar.es_deposito({"type": "transfer", "direction": "out"})


def test_main_con_un_belo_falso_solo_lee(monkeypatch, tmp_path, capsys):
    llamadas = []

    class BeloFalso:
        def _llamar(self, herramienta, argumentos=None, escritura=False):
            llamadas.append(herramienta)
            assert not escritura
            if herramienta == "belo_list_transactions":
                return {"data": [DEPOSITO, {"type": "swap", "id": "otra"}]}
            return {**DEPOSITO, "detalle_extra": {"bank": "x"}}

        def cerrar(self):
            llamadas.append("cerrar")

    monkeypatch.setattr("backend.belo.mcp.ClienteBeloMCP", BeloFalso)
    monkeypatch.setattr(inspeccionar.config, "ruta_datos", lambda: tmp_path)
    inspeccionar.main()

    assert set(llamadas) == {"belo_list_transactions", "belo_get_transaction", "cerrar"}
    assert llamadas[-1] == "cerrar"
    guardado = json.loads((tmp_path / "inspeccion_depositos.json").read_text(encoding="utf-8"))
    assert guardado["lista"]["depositos_revisados"] == 1
    assert any(c["campo"] == "detalle_extra.bank" for c in guardado["detalle"]["campos"])
    salida = capsys.readouterr().out + json.dumps(guardado)
    assert "Transacciones leídas: 2 (por tipo: deposit 1, swap 1)" in salida
    assert not any(dato in salida for dato in DATOS_PERSONALES)


@pytest.mark.parametrize("valor,tipo", [(None, "nulo"), (True, "sí/no"), (3, "número"), ("", "texto vacío"),
                                        ("a", "texto"), ([1], "lista"), ({"a": 1}, "objeto")])
def test_tipos(valor, tipo):
    assert inspeccionar._tipo(valor) == tipo
