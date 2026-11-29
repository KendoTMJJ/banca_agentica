# Backend de la banca agéntica (FastAPI + LangGraph). Lo usa deploy/compose.yml.
#
#   docker build -t banca-backend backend/
#
# Un solo proceso a propósito: los vigías (hilos), las cachés en memoria y SQLite asumen UNA instancia.
# No subas --workers ni lo escales horizontalmente sin antes mover los datos a una base compartida.

# ---------------------------------------------------------------- 1) dependencias con uv (exactas: uv.lock)
FROM python:3.13-slim AS dependencias

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app
# Primero solo lo que define las dependencias: si el código cambia, esta capa queda en caché.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# ---------------------------------------------------------------- 2) imagen final: sin uv ni compiladores
FROM python:3.13-slim

RUN groupadd --system banca && useradd --system --gid banca --home /app banca \
    && mkdir -p /datos && chown banca:banca /datos

WORKDIR /app
COPY --from=dependencias --chown=banca:banca /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    # Datos persistentes (bases, checkpoints, sesiones, llaves de desarrollo): un volumen en /datos.
    RUTA_DATOS=/datos \
    API_RECARGAR=false

USER banca
VOLUME ["/datos"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/salud', timeout=4).status == 200 else 1)"

# Detrás de Caddy: --proxy-headers para que la IP y el esquema (https) sean los del cliente.
CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1"]
