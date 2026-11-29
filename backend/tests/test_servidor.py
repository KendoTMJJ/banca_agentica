"""La recarga de desarrollo en Windows no manda Ctrl+C a toda la consola (mataba npm run dev)."""

import sys

import pytest
from uvicorn.supervisors import basereload

from backend import servidor


@pytest.fixture
def restart_original(monkeypatch):
    monkeypatch.setattr(basereload.BaseReload, "restart", basereload.BaseReload.restart)


class Proceso:
    def __init__(self, nombre):
        self.nombre, self.pasos = nombre, []

    def terminate(self):
        self.pasos.append("terminate")

    def join(self):
        self.pasos.append("join")

    def start(self):
        self.pasos.append("start")


@pytest.mark.skipif(sys.platform != "win32", reason="solo Windows reinicia con CTRL_C_EVENT")
def test_en_windows_la_recarga_termina_el_worker_sin_ctrl_c(monkeypatch, restart_original):
    import os

    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("no debe mandar Ctrl+C a la consola"))
    nuevo = Proceso("nuevo")
    monkeypatch.setattr(basereload, "get_subprocess", lambda **_: nuevo)
    assert servidor.recargar_sin_ctrl_c()

    viejo = Proceso("viejo")
    supervisor = type("Supervisor", (), {"process": viejo, "config": None, "target": None, "sockets": []})()
    basereload.BaseReload.restart(supervisor)
    assert viejo.pasos == ["terminate", "join"]
    assert supervisor.process is nuevo and nuevo.pasos == ["start"]


def test_fuera_de_windows_no_toca_uvicorn(monkeypatch, restart_original):
    original = basereload.BaseReload.restart
    monkeypatch.setattr(servidor.sys, "platform", "linux")
    assert not servidor.recargar_sin_ctrl_c()
    assert basereload.BaseReload.restart is original


def test_sin_recarga_no_se_parchea(monkeypatch, restart_original):
    llamado = []
    monkeypatch.setattr(servidor, "recargar_sin_ctrl_c", lambda: llamado.append(True))
    monkeypatch.setattr(servidor.uvicorn, "run", lambda *a, **k: None)
    monkeypatch.setenv("API_RECARGAR", "false")
    servidor.main()
    assert not llamado
