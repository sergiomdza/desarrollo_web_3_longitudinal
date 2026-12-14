Equipo #5

# Integrantes

- Carlos Canto
- Abraham Gonzales
- Kevin Vicente
- Vicente Carrera
- Dulmy Tamayo

# Descripción del módulo y de la entidad implementada.

El modulo nos permite crear, consultar y actualizar, eliminar usuarios mediante la Api desarollada con fastapi. Los datos son ingresados a una base de datos de MONGODB, en la base de datos nuestro equipo que trata de usuarios colocamos la coleccion con el nombre de auth_usuarios.

Las entidades o los modelos pydantic llevan

- ID
- NOMBRE
- APELLIDO
- EMAIL
- ROLE
- ACTIVOS

Los roles son los siguientes :

- ADMIND
- USUARIO
- MOD

Al crear un usuario solicitamos mediante los requisitos de los modelos minimo 8 caracteres, aun que por el momento no se hace el cifrado o se almacena para realizar autentificacion.

# Tabla de endpoints

Metodos Rutas Descripcion
GET /usuarios/health Comprueba el estado de la api y la conexion a MONGODB
GET /usuarios/ Obtiene todos los usuarios
GET /usuarios/{user_id} Consultar usuario por id
POST /usuarios/create Crea un usuario y verifica que no exista el email
PUT /usuarios/update/{user_id} Actualiza los comapos del usuario
DELETE /usuarios/delete/{user_id} Elimina un usuario por su id

GET /auth/validate Valida el token de inicio de sesión
POST /auth/token Inicia sesión con correo y contraseña
POST /auth/forgot_password Obtener token para reiniciar contraseña con correo
POST /auth/reset_password Resetear contraseña con el token de reset

# INTRUCIONES PARA LEVANTAR DESDE CERO

Tener instalados Docker, Kind y kubectl, con Docker en ejecución. Ejecutar los siguientes comandos desde la raíz del repositorio

- Crear el clouster y namespace
  kind create cluster --name web3
  kubectl create namespace proyecto-final

- Cargar la imagen de MongoDB y aplicar los manifiestos
  docker pull mongo:7.0
  kind load docker-image mongo:7.0 --name web3

kubectl apply -f kubernetes/mongo_statefulset.yaml
kubectl apply -f kubernetes/equipo_5/backend_deployment.yaml

- Verificar el despliegue

kubectl rollout status statefulset/mongo -n proyecto-final
kubectl rollout status deployment/backend -n proyecto-final
kubectl get pods -n proyecto-final
kubectl get services -n proyecto-final

- Habilitar el acceso local
  kubectl port-forward service/backend-service 8000:8000 -n proyecto-final

- Probar el API
  poetry run fastapi dev app/main.py

# CÓMO CORRER LAS PRUEBAS

## Pruebas unitarias

En PowerShell, desde backend\users, configura valores locales de prueba y
ejecuta pytest con el mismo mínimo de cobertura usado por CI:

powershell
$env:MONGO_URL = "mongodb://localhost:27017"
$env:MONGO_DATABASE = "users_test"
$env:SECRET_KEY = "test-secret-key-local-only"
$env:ALGORITHM = "HS256"
$env:ACCESS_TOKEN_EXPIRE_MINUTES = "30"
poetry run python -m pytest --cov=app --cov-fail-under=70

El workflow de CI ejecuta esa misma suite y requiere al menos 70% de cobertura.

## Pruebas k6

CD kubernetes/k6

./correr_k6_resiliencia.sh
./KindDiagnostico.bash

# RUNBOOK DE FALLAS PROBABLES

1. Servicio de usuarios o una dependencia no responde

- Revisar: En Prometheus, /targets y el job usuarios; en Grafana, dashboard _Usuarios_ (paneles _Requests por status code_ y _Tasa de errores 5xx_). En Explore → Loki: {app="users-backend"}
- Acción inicial: Revisar pods, eventos y logs con kubectl describe pod y kubectl logs. Si el target está DOWN, comprobar Service/endpoints y puerto 8000; corregir la causa antes de reiniciar el Deployment.

2. MongoDB no disponible

- Revisar: Dashboard _Usuarios_: errores 5xx; Loki: {app="users-backend"} \|= "mongo" o {app="users-backend"} \|= "timeout". Revisar también kubectl get pods,statefulset,svc -n proyecto-final
- Acción inicial: Comprobar mongo-0, el Service mongo-service, el PVC y los eventos de MongoDB. Si MongoDB no está listo, revisar sus logs y almacenamiento; restaurar la dependencia y confirmar /usuarios/health antes de validar el API.

3. Latencia elevada

- Revisar: Dashboard _Usuarios, panel **Latencia; comparar endpoint/método y errores. Durante una ejecución K6, usar el dashboard **K6 - Pruebas de carga (notificaciones)_ para ver p95, VUs y recursos. Loki: {app="users-backend"} \|= "timeout"
- Acción inicial: Identificar primero el endpoint y si la latencia coincide con saturación de CPU/memoria o errores de MongoDB. Revisar kubectl top pods -n proyecto-final (si Metrics Server está disponible), logs y consultas lentas; corregir el cuello de botella y repetir la medición.
