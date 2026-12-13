# Imagen de los TRES emisores simulados (herramienta de prueba de Auditorías).
# Una sola imagen; cada Deployment elige su módulo con SIMULADOR_MODULO.
# Contexto de build: backend/audits (comparte pyproject/poetry.lock y app/models).
#
#   docker build -f simuladores/Dockerfile -t audits-simuladores:$(git rev-parse HEAD) .
#
# No contiene claves privadas ni tokens: llegan por Secret en tiempo de ejecución.
FROM python:3.14-slim

WORKDIR /app

RUN pip install --no-cache-dir "poetry==2.4.1"

COPY pyproject.toml poetry.lock ./
RUN poetry config virtualenvs.create false \
    && poetry install --only main,simuladores --no-root --no-interaction --no-ansi

COPY app ./app
COPY simuladores ./simuladores
# .dockerignore excluye simuladores/.secretos y .ejecuciones del contexto de build.
RUN useradd --uid 10001 --no-create-home simulador
USER 10001

EXPOSE 8080

CMD ["uvicorn", "simuladores.servicio:crear_app_desde_entorno", "--factory", "--host", "0.0.0.0", "--port", "8080"]
