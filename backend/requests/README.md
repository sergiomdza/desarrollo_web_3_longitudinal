Equipo #4

Descripcion del modulo: El módulo esta destinado a gestionar solicitudes y préstamos de activos realizadas por el sistema. Este módulo nos permite crear, actualizar, eliminar y consultar en las distintas peticiones de los usuarios. Las distintas petiviones se encuentran en una base de datos.

Entidades involucradas:
Requests // Guarda el solicitante, el responsable, los activos, las fechas de entrega y devolución, la aprobación (Pending, Approved, Denied) y el estado (Requested, Lended, Completed).
Usuarios // Comunica por medio de httpx para validar la sesión y en base a los permisos de la cuenta los endpoints que podrás usar.
Productos // Comunica por medio de httpx para marcar los activos como prestado o libre, si uno falla no se presta ninguno.
Notificaciones // Comunica por medio de httpx para avisar al solicitante y al responsable cuando se crea, acepta, deniega o completa una solicitud.
Reportes // Consulta nuestro GET Requests para sacar sus estadísticas.

Permisos:
Admin // Consulta, crea, aprueba, completa y elimina.
Mod // Consulta.
Usuario // Consulta y crea.

Tabla de enpoints:
health_router // GET que recibe el status para saber si esta funcionando.
metrics // GET que expone las métricas para Prometheus.

request_router:
GET Requests // Consulta los request de la bd en general.
POST Requests // Generas un request llenando los datos.
GET Requests {id} // Consulta el request de la bd que contenga el ID ingresado.
DELETE Requests {id} // Elimina el request ingresado por ID si sigue pendiente.
PUT Requests {id} Approval // Marca una solicitud como aceptada o denegada
PUT Requests {id} Complete // Marca una solicitud como completada.

Instrucciones para levantar:
Para crear el namespace si no lo tienes creado aplica kubectl create namespace proyecto-final
Si quieres corroborar que lo tengas utiliza kubectl get namespaces
Para ejecutar el dockerfile ubicate dentro de la carpeta de /requests y realiza el comando.
docker build -t backend_requests

Cluster:
Desde la raíz del repositorio, crea el cluster y levanta nuestro servicio
bash kubernetes/requests/setup_app.sh

Aplicar manifiestos:
Desde la raíz del repositorio, levanta los servicios de todos los equipos con Prometheus, Grafana y Loki
bash kubernetes/levantar_todo.sh
Para usar la versión final de productos
kubectl set image deployment/categorias-ubicaciones-api categorias-ubicaciones=ghcr.io/sergiomdza/categorias-ubicaciones:ecbc710 -n proyecto-final
Para abrir nuestro servicio en http://localhost:8002/docs
kubectl port-forward svc/requests-service 8002:8000 -n proyecto-final

Variables de entorno (archivo .env dentro de /requests):
MONGO_USER y MONGO_PASSWORD // Los de kubernetes/requests/secret.yaml
MONGO_HOST=localhost
MONGO_PORT=27017
MONGO_DB=database_proyecto
USERS_SERVICE_URL=http://127.0.0.1:8001
PRODUCTS_SERVICE_URL=http://127.0.0.1:8000

Probar API:
1.Primero ejecutar este comando en una terminal que apunte a /kubernetes
kubectl port-forward svc/mongo-service 27017:27017 -n proyecto-final
2.En otra terminal abrir usuarios para validar la sesión
kubectl port-forward svc/users-service 8001:8000 -n proyecto-final
3.Despues correr el crud en una terminal que a punte a /requests
poetry install --no-root
poetry run uvicorn app.main:app --reload --port 8002
4.Iniciar sesión con POST /auth/token de usuarios, sin la cookie access_token los endpoints responden 401

Correr servicios:
Para correr el los distintos servicios dentro de la carpeta de cada módulo en una terminal separada corre los siguientes comandos
poetry run uvicorn app.main:app --reload --port (Numero del puerto que gustes que no repita con el de otro modulo)
kubectl port-forward service/mongo-service 27017:27017 -n proyecto-final

Ejecutar script para crear la tabla "Requests" y poblarlo:
1. Ir al dirrectorio de requests
cd backend
cd requests
2. poetry run python create_table_mongo.py

Correr prueba de carga (con todo levantado, desde la raíz del repositorio en Git Bash):
1.Usar la imagen de equipo_4_final
kubectl set image deployment/requests-backend requests-backend=ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-requests:equipo_4_final-latest -n proyecto-final
2.Para ver CPU y memoria de los pods con kubectl top pods -n proyecto-final
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.9.1/components.yaml
kubectl patch deploy metrics-server -n kube-system --type=json -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
3.Correr la prueba
kubectl run k6-prestamos --rm -i --restart=Never --pod-running-timeout=5m --image=grafana/k6:1.8.3 -n proyecto-final -- run - < backend/requests/carga/carga.js
SLOs // Latencia p95 menor a 1 s y errores 5xx menores a 1% con 20 usuarios virtuales.

Runbook (dashboard de Préstamos / Solicitudes en Grafana y logs en Explore con Loki):
Primero revisar que pod esta caído con kubectl get pods -n proyecto-final
Usuarios caído // El Panel 2 muestra 503 en todos los endpoints. Levantarlo con kubectl scale deployment/backend --replicas=2 -n proyecto-final
MongoDB caído // El Panel 2 muestra 502 o 503 en todos los endpoints porque Usuarios usa el mismo Mongo. Reiniciarlo con kubectl rollout restart statefulset/mongo -n proyecto-final
Productos caído // El Panel 2 muestra 502 o 503 en approval y complete. Buscar en Loki {app="requests-backend"} |= "servicio de productos" y levantarlo con kubectl scale deployment/categorias-ubicaciones-api --replicas=2 -n proyecto-final
Notificaciones caído // Las solicitudes se guardan pero no llega el aviso. Buscar en Loki {app="requests-backend"} |= "Error al enviar notificación" y levantarlo con kubectl scale deployment/notificaciones --replicas=2 -n proyecto-final
Latencia alta // El Panel 3 muestra que endpoint tiene el p95 alto. Si son todos revisar Usuarios y Mongo, si no reiniciar el nuestro con kubectl rollout restart deployment/requests-backend -n proyecto-final

Integrantes del equipo:
CAMPOS DAGUER EMILIO
COBOS BRACAMONTE JOSHUA ARTURO
GUILLERMO PIÑA ANDERSON
ROSADO SANTIAGO ANGEL EFREN
SALDAÑA PACHECO ANDRES
YUPIT BENITEZ ROBERTO

-------------------------------------------
PARCIAL 2
## Contrato de observabilidad (Proyecto 2)

### Identificación del servicio
- Label `app` del pod y valor de `service` en los logs: `requests-backend`
    (Se requiere cambiar el label por que el stack de monitoreo del profe lo busca como `requests-backend`
                                                                v
                                                                v
                                                                v    
    label = "app in (products-backend,users-backend,requests-backend,reports-backend,audits-backend,notifications-backend)" )
- Se configura en el ConfigMap con la variable `SERVICE_NAME`

### Métricas (endpoint `/metrics`)
| Métrica | Tipo | Labels |
|---|---|---|
| `http_requests_total` | counter | app, method, handler, status |
| `http_request_duration_seconds` | histogram | app, method, handler |
| `http_response_size_bytes` | histogram | app, method, handler |

- `handler` es la plantilla de la ruta (`/requests/{id}`), nunca el ID real.
- `status` es el código exacto (200, 201, 404, 422, 500), no agrupado (2xx).
- No se miden `/health` ni `/metrics`.

### Logs
- JSON, una línea por evento, en stdout.
- Campos obligatorios: `timestamp`, `level`, `service`, `message`.
- Campos de contexto cuando apliquen: `request_id`, `method`, `path`,
  `status_code`, `duration_ms`, `error`.
- Niveles: INFO (crear/actualizar/eliminar, inicio/apagado),
  WARNING (no encontrado, validación fallida), ERROR (fallas de MongoDB).
- No se loggea: `/health`, `/metrics`, access log de uvicorn,
  credenciales ni la URI de MongoDB.

Prometheus

1. Desde la raíz del repositorio, seleccionar el contexto de Kubernetes:
   kubectl config use-context kind-web3
2. Aplicar el manifiesto compartido que contiene el ConfigMap:
   kubectl apply -f kubernetes/monitoring_tools.yaml
3. Reiniciar Prometheus para cargar la configuración:
   kubectl rollout restart deployment/prometheus -n default
4. Verificar que Prometheus esté disponible:
   kubectl get pods -n default -l app=prometheus
5. Habilitar el acceso local:
   kubectl port-forward -n default svc/prometheus-service 9090:9090
6. Abrir http://localhost:9090/targets y localizar el job solicitudes.
7. Comprobar consultas (prometheus_queries.md).

Grafana

1. Stack compartido (Prometheus, Grafana, Loki, Alloy):
   kubectl apply -f kubernetes/monitoring_tools.yaml
   kubectl apply -f kubernetes/logging.yaml
2. Nuestro servicio:
   kubectl apply -f kubernetes/requests/backend_configmap.yaml
   kubectl apply -f kubernetes/requests/backend_deployment.yaml
3. Abrir Grafana:
   kubectl port-forward svc/grafana-service 3000:3000
   http://localhost:3000 (usuario: grafana_admin / contraseña: web3)
4. Importar el dashboard: Dashboards → New → Import → subir
   `kubernetes/requests/grafana-dashboard.json` → Import.

Si tenías desplegado el servicio del Proyecto 1, bórralo antes del paso 2:
   kubectl delete deployment backend-requests -n proyecto-final
   kubectl delete service backend-requests-service -n proyecto-final
