"""Configuración del servicio: todo se lee de variables de entorno
(inyectadas por el ConfigMap y el Secret de Kubernetes)."""

import os

MONGO_URI = os.environ["MONGO_URI"]
MONGO_DB = os.environ["MONGO_DB"]
MONGO_COLLECTION = os.environ["MONGO_COLLECTION"]
MONGO_TIMEOUT_MS = int(os.getenv("MONGO_TIMEOUT_MS", "2000"))

# Dirección de cada dependencia: el nombre de su Service de Kubernetes (ver ConfigMap).
# Son obligatorias: es mejor no arrancar que arrancar apuntando a un lugar equivocado.
PRESTAMOS_URL = os.environ["PRESTAMOS_URL"].rstrip("/")
CATEGORIAS_URL = os.environ["CATEGORIAS_URL"].rstrip("/")
USUARIOS_URL = os.environ["USUARIOS_URL"].rstrip("/")

# Ninguna llamada saliente puede esperar más que esto (segundos).
DEP_TIMEOUT_CONEXION = float(os.getenv("DEP_TIMEOUT_CONEXION", "1"))
DEP_TIMEOUT_LECTURA = float(os.getenv("DEP_TIMEOUT_LECTURA", "2"))
# Reintentos: intentos totales, espera base (se duplica en cada intento) y tiempo
# después del cual ya no se vuelve a intentar.
DEP_INTENTOS = int(os.getenv("DEP_INTENTOS", "3"))
DEP_ESPERA_BASE = float(os.getenv("DEP_ESPERA_BASE", "0.1"))
DEP_PRESUPUESTO = float(os.getenv("DEP_PRESUPUESTO", "3"))
