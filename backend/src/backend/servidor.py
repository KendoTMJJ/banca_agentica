"""Levanta la API con la configuración de backend/.env: ``uv run backend``."""

import sys

import uvicorn

from backend import config


def recargar_sin_ctrl_c() -> bool:
    """En Windows, la recarga de uvicorn reinicia el worker con ``os.kill(pid, CTRL_C_EVENT)``, y
    Windows entrega ese Ctrl+C a TODA la consola: al guardar un archivo moría ``npm run dev`` (y el
    frontend), y el backend quedaba huérfano, sin forma de apagarlo con Ctrl+C.

    Aquí el worker se reinicia con ``terminate()``, como uvicorn ya hace en Linux y macOS. Solo afecta
    la recarga de desarrollo; el apagado normal (Ctrl+C) no cambia. Devuelve si se aplicó.
    """
    if sys.platform != "win32":
        return False
    from uvicorn.supervisors import basereload

    get_subprocess = getattr(basereload, "get_subprocess", None)
    if get_subprocess is None or not hasattr(basereload.BaseReload, "restart"):
        return False   # otra versión de uvicorn: se deja su comportamiento

    def reiniciar(self) -> None:
        self.process.terminate()
        self.process.join()
        self.process = get_subprocess(config=self.config, target=self.target, sockets=self.sockets)
        self.process.start()

    basereload.BaseReload.restart = reiniciar
    return True


def main() -> None:
    recargar = config.api_recargar()
    if recargar:
        recargar_sin_ctrl_c()
    uvicorn.run("backend.app:app", host=config.api_host(), port=config.api_puerto(),
                reload=recargar, reload_dirs=[str(config.RAIZ_BACKEND / "src")])


if __name__ == "__main__":
    main()
