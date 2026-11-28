"""Levanta la API con la configuración de backend/.env: ``uv run backend``."""

import uvicorn

from backend import config


def main() -> None:
    uvicorn.run("backend.app:app", host=config.api_host(), port=config.api_puerto(),
                reload=config.api_recargar(), reload_dirs=[str(config.RAIZ_BACKEND / "src")])


if __name__ == "__main__":
    main()
