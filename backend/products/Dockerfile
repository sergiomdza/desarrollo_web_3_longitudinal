# Imagen de Categorías & Ubicaciones, en dos etapas:
#   1. builder: instala Poetry y, con él, las dependencias de producción en
#      /app/.venv (versiones exactas de poetry.lock).
#   2. final: solo Python + ese .venv + el código. Poetry y sus dependencias no
#      llegan a la imagen final: menos paquetes, menos vulnerabilidades para
#      Trivy y una imagen más chica.
# La construye y publica el pipeline (.github/workflows/categorias_ubicaciones_build_image.yaml).

FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    POETRY_VERSION=2.3.4 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true

WORKDIR /app
RUN pip install "poetry==${POETRY_VERSION}"

# Primero solo las dependencias, para aprovechar la caché de capas
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root


FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}"

WORKDIR /app

# Usuario sin privilegios (el Deployment exige runAsNonRoot)
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app

COPY --from=builder /app/.venv /app/.venv
COPY . .

USER 10001
EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
