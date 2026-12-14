INTRUCCIONES GENERALES:

- MAIN estará reservado para entregas finales
- CADA equipo trabajando en su modulo tendrá su rama siguiendo esta nomenclatura: equipo\_#

```text
Estructura del proyecto:
/root
├── .github/
│   └── workflows/          # CI/CD Pipelines
├── kubernetes/
│   ├── ...                 # Common resources
│   └── equipo_#/
│       └── ...             # Deployment de la aplicación FastAPI
└── backend/
    └── equipo_#/
        ├── ...             # Código Python del backend
        ├── pyproject.toml  # Configuración y dependencias de Poetry
        ├── poetry.lock
        └── Dockerfile
```
Utilizaremos el mismo cluster de Kubernetes que ya teníamos -> Será necesario utilizar un namespace diferente llamado proyecto-final
PARA CREAR EL NAMESPACE HAY QUE CORRER EL SIGUIENTE COMANDO:
kubectl create namespace proyecto-final

> Nota: en la práctica, la carpeta de cada equipo dentro de `backend/` se
> nombra según el módulo que desarrolla. El Equipo 2 trabaja en
> `backend/products`, el microservicio de **Categorías & Ubicaciones**.

## Requisitos locales

- [Docker](https://www.docker.com/) (con el daemon corriendo)
- [Poetry](https://python-poetry.org/) >= 2.0
- Python >= 3.10 (el Dockerfile y el pipeline usan 3.12). Desde el proyecto final
  `backend/products` pide 3.10: la versión de `anyio` que corrige una
  vulnerabilidad CRITICAL (CVE-2026-63374) ya no soporta 3.9.
- [kind](https://kind.sigs.k8s.io/) + `kubectl`, solo si vas a probar el stack de Categorías & Ubicaciones en Kubernetes
- [OpenLens](https://github.com/MuhammedKalkan/OpenLens) (opcional), para ver pods/deployments/servicios con una UI en vez de `kubectl`

## Primeros pasos tras clonar el repo

Para el servicio de **Categorías & Ubicaciones** (`backend/products`):

```bash
cd backend/products

# Instalar dependencias (usa el poetry.lock del repo, no lo regeneres sin avisar al equipo)
poetry install

# Correr las pruebas
poetry run pytest

# Levantar el servicio junto con MongoDB
docker compose up -d --build
```

Verifica que todo esté arriba:

```bash
curl http://localhost:8000/health
# {"status":"ok","database":"ok"}
```

La documentación interactiva de la API queda disponible en
http://localhost:8000/docs.

Para apagar todo:

```bash
docker compose down -v
```

> ⚠️ Si `poetry install` falla con un mensaje como _"pyproject.toml changed
> significantly since poetry.lock was last generated"_, es porque alguien
> modificó `pyproject.toml` sin correr `poetry lock` después. No lo
> regeneres por tu cuenta en una rama compartida sin avisar: el lock es un
> archivo del equipo y cambiarlo puede afectar a todos. Avisa en el canal del
> equipo y coordinen quién corre `poetry lock` y sube ese commit.

## Desplegar en Kubernetes (Equipo 2)

Los manifiestos de Categorías & Ubicaciones viven junto a su código, en
[`backend/products/k8s/`](backend/products/k8s). Un solo script levanta desde
cero el cluster kind `web3`, metrics-server, Mongo, Usuarios, Auditoría,
Prometheus/Grafana/Loki/Alloy y el módulo (Deployment con probes, recursos,
HPA y PDB), e importa su dashboard:

```bash
bash backend/products/k8s/setup_app.sh
kubectl port-forward -n proyecto-final service/categorias-ubicaciones-service 8000:8000
# http://localhost:8000/docs
```

La imagen la publica el pipeline en `ghcr.io/sergiomdza/categorias-ubicaciones`
con el SHA corto del commit (nunca `latest`), para `linux/amd64` y
`linux/arm64`. Detalles (probes, requests/limits, HPA, demostraciones de
resiliencia y rollout, CI/CD): [backend/products/README.md](backend/products/README.md).

> Si `mongo-0` se traba en `ContainerCreating`, puede ser que el nodo donde
> cayó el pod todavía esté descargando `mongo:7.0`. Para no esperar, precárgala
> con `kind load docker-image mongo:7.0 --name web3`.

## CHEAT SHEET

-- DESCARGAR IMAGEN DE MONGO --

```bash
docker pull mongo:7.0
```

-- CADA QUE CAMBIEN EL CÓDIGO EN EL BACKEND TIENEN QUE CORRER ESTOS DOS --

- CREAR LA IMAGEN EN LOCAL (desde `backend/<modulo>`):

```bash
docker build -t <nombre-imagen> .
```

- SUBIRLA A LOS KIND NODES:

```bash
kind load docker-image <nombre-imagen>:latest --name web3
```

-- APLICAR EL DEPLOYMENT DE MONGO (compartido entre equipos) --

```bash
kubectl apply -f kubernetes/mongo_statefulset.yaml
```

-- CÓMO SABER SI EL CLUSTER DE KIND ESTÁ VIVO --

```bash
kubectl cluster-info --context kind-web3
kubectl get nodes
```

-- CREAR CLUSTER DE KIND --

```bash
kind create cluster --name web3
```

> El Equipo 2 tiene sus manifiestos completos en `backend/products/k8s/` (ver
> [Desplegar en Kubernetes](#desplegar-en-kubernetes-equipo-2) arriba). Si tu
> equipo necesita los suyos, sigue el mismo patrón: Secret, ConfigMap,
> Deployment, Service y un `setup_app.sh`, todo en el namespace `proyecto-final`
> y con nombres prefijados por módulo.

## Estado por módulo

| Módulo                              | Carpeta                 | README                                                             | Kubernetes                |
| ----------------------------------- | ----------------------- | ------------------------------------------------------------------ | ------------------------- |
| Categorías & Ubicaciones (Equipo 2) | `backend/products`      | [backend/products/README.md](backend/products/README.md)           | ✅ `backend/products/k8s/` |
| Auditorías                          | `backend/audits`        | [backend/audits/README.md](backend/audits/README.md)               | —                         |
| Notificaciones                      | `backend/notifications` | [backend/notifications/README.md](backend/notifications/README.md) | —                         |
| Reportes                            | `backend/reports`       | [backend/reports/README.md](backend/reports/README.md)             | —                         |
| Solicitudes                         | `backend/requests`      | [backend/requests/README.md](backend/requests/README.md)           | —                         |
| Usuarios                            | `backend/users`         | [backend/users/README.md](backend/users/README.md)                 | —                         |
