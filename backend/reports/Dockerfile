# --- Etapa 1: instala las dependencias con Poetry en un entorno virtual ---
FROM python:3.12-slim AS dependencias
ENV POETRY_VIRTUALENVS_IN_PROJECT=true POETRY_NO_INTERACTION=1
WORKDIR /app
RUN pip install --no-cache-dir "poetry==2.4.1"
# Solo los archivos de dependencias: aprovecha la caché de capas
COPY pyproject.toml poetry.lock ./
RUN poetry install --no-root --only main --no-cache

# --- Etapa 2: imagen final, sin Poetry ni herramientas de construcción ---
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
RUN useradd --uid 10001 --no-create-home app
COPY --from=dependencias /app/.venv ./.venv
COPY . .
USER 10001
EXPOSE 8000
# exec form: uvicorn es PID 1 y recibe el SIGTERM; termina las requests en curso al apagarse.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "20"]
