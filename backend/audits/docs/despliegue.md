# Despliegue de Auditorías en Kind

Responsable: Juan Ake. Base: `equipo_1_ord_juan` (`808ac6b`). Esta entrega no modifica
contrato, API, autenticación ni el stack compartido. Fuente única del módulo: `backend/audits/k8s/`.

## Requisitos y seguridad

Docker activo, Kind, kubectl con Kustomize, Python 3 y Bash. Windows: WSL2 con Docker.
La API y los simuladores ejecutan Python 3.14 dentro de sus imágenes; no se instala Poetry en otros módulos.
Docker de esta prueba: 8 CPU y 4 GiB; la máquina tiene 8 GiB. Se pausó el Kind antiguo `web3`,
sin borrar sus datos, porque ejecutar ambos clústeres a la vez impidió arrancar el plano de control.
CISO Assistant se detuvo con autorización durante las mediciones; se restauró al cerrar el trabajo. Ver datos reales en `reporte_rendimiento.md`.

Las fallas de los scripts propios exigen un contexto `kind-audits-*`. Ningún script de despliegue
borra PVCs, bases ni ejecuta un seed. Mongo es UNA instancia persistente, no alta disponibilidad.
Los nombres DB_Proyecto/auditorias se conservan. El nuevo StatefulSet tiene PVC propio:
no copia ni transforma la base histórica del cluster anterior. Para conservar una instalación
existente hay que preparar un respaldo/migración con su dueño y configurar su conexión antes de mover clientes;
no aplicar un Secret generado a un Mongo ya inicializado con otra contraseña.

## Crear el entorno aislado sin cambiar el contexto habitual

Desde la raíz del repositorio:

```bash
export AUDITS_STATE_DIR="${TMPDIR:-/tmp}/audits-juan-ake"
KIND_CLUSTER_NAME=audits-juan-ake bash backend/audits/k8s/crear_kind.sh
export KUBECONFIG="$AUDITS_STATE_DIR/kubeconfig"
export KUBE_CONTEXT=kind-audits-juan-ake
```

El nodo está fijado al mismo digest de Kind que el CI de Emiliano (Kubernetes 1.36.4).
La configuración de un nodo es deliberada para la memoria disponible: no prueba tolerancia a caída de nodo.
Si el clúster ya existe se conserva; no se reinicializa su almacenamiento.

## Elegir imagen e instalar

La imagen publicada y verificada al iniciar el trabajo es:
`ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits:6e6720beb8f7c146a8b81e13aee12ec8006b0d09`.
[Actions exitoso de Emiliano](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49046310227).
Índice publicado: `sha256:91802c1f6e190e1508a0d6b3adddc80176c2e341d5a7af3bd0b51d0584cc4f15`, amd64 y arm64.
Esa versión es anterior a las métricas de negocio de Juan Felipe. Para la integración completa local
se probó la candidata `808ac6b1155517c6a22e06796feb5035f81854c5`; NO se presenta como imagen publicada ni como CI aprobado.
Después de integrar esta rama, Emiliano debe publicar el SHA del conjunto aprobado y desplegarlo con el mismo render.

```bash
# Versión REALMENTE publicada: el script verifica la existencia antes de desplegar.
bash backend/audits/k8s/desplegar.sh --context "$KUBE_CONTEXT" \
  --sha 6e6720beb8f7c146a8b81e13aee12ec8006b0d09

# Desarrollo: construir el código que se quiere probar, sin fingir una publicación.
SHA_CANDIDATA=$(git rev-parse HEAD)
REPO=ghcr.io/sergiomdza/desarrollo_web_3_longitudinal-audits
docker build -t "$REPO:$SHA_CANDIDATA" backend/audits
bash backend/audits/k8s/desplegar.sh --context "$KUBE_CONTEXT" \
  --sha "$SHA_CANDIDATA" --candidata-local
```

El script crea dos Secrets con contraseña aleatoria únicamente si no existen; no imprime su contenido
ni los versiona y no rota credenciales de una base persistente. Espera Mongo/API y ejecuta `python -m app.schema`:
validador e índices de Eliam sin eliminar registros. ConfigMap para parámetros; Secret para URI/credenciales.
Sin `audits-auth-config` las operaciones de negocio fallan cerradas, no se deshabilita autenticación.
Para producción configurar la clave pública, algoritmo, emisor y audiencia reales acordados con Kevin.

## Simulación explícita y observabilidad

```bash
# Solo en el clúster de prueba. Reutiliza el emisor CLI y los tres simuladores de Kevin.
bash backend/audits/k8s/demo.sh "$KUBE_CONTEXT" "$REPO:$SHA_CANDIDATA"
bash backend/audits/k8s/preparar_generador.sh "$KUBE_CONTEXT" "$REPO:$SHA_CANDIDATA"
bash backend/audits/k8s/observabilidad.sh "$KUBE_CONTEXT"
bash backend/audits/k8s/metrics_server.sh "$KUBE_CONTEXT"
```

El issuer de prueba es una herramienta CLI, no un proveedor de producción desplegado automáticamente.
Las claves/tokens quedan en el directorio privado temporal `$AUDITS_STATE_DIR/secretos`, fuera de Git.
Los tres emisores son pods separados y hacen HTTP real al DNS del Service de Auditorías.
La imagen de simuladores se construye para la arquitectura local. La candidata se probó en ARM64;
el índice publicado anterior soporta AMD64/ARM64. No confundir esa comprobación con CI multiarch de esta candidata.

`observabilidad.sh` aplica SIN EDITAR los archivos compartidos existentes en el clúster aislado.
Se detiene si detecta otra instancia en otro namespace. En un clúster compartido existente se reutiliza
el stack de su dueño y se incorpora solo el job del módulo, no se despliega una segunda instancia.
Prometheus descubre los pods por DNS de `audits-metrics`, sin balancear los contadores entre réplicas.
El colector adicional de simuladores es el archivo ya entregado por Juan Felipe, con nombres propios y el mismo Loki.

En terminales separadas, manteniéndolas abiertas:

```bash
kubectl -n proyecto-final port-forward svc/audits-service 18005:8001
kubectl -n proyecto-final port-forward svc/grafana-service 15000:3000
kubectl -n proyecto-final port-forward svc/prometheus-service 15090:9090
```

API: http://localhost:18005/docs; Grafana: http://localhost:15000/d/audits-api;
Prometheus: http://localhost:15090/targets. Los puertos deben estar libres.
Importación (usa Secret de Grafana en memoria, no imprime credenciales):

```bash
python3 backend/audits/k8s/importar_dashboard.py --context "$KUBE_CONTEXT"
# Reglas originales y comprobación de targets de Juan Felipe:
GRAFANA_PORT=15001 PROM_PORT=15091 bash kubernetes/audits/importar_dashboard_audits.sh
```

Las credenciales del stack compartido se configuran por su propio Secret; no usar valores de demostración en producción.
Si se cambió la contraseña dentro de Grafana, hay que proporcionar la credencial vigente al importador original,
no asumir que coincide con el Secret inicial.

## Recursos, probes y actualización

La API conserva al menos dos réplicas; HPA opcional 2–4, CPU objetivo 60 % de requests.
`/health` mide el proceso, no Mongo: una caída de DB produce 503 de negocio, no ciclos de reinicio de API.
Startup: hasta 60 s; readiness cada 5 s (3 fallos, timeout 5 s); liveness cada 10 s (6 fallos, timeout 10 s).
La carga exploratoria del host limitado causó falsos reinicios con timeout de 3 s; el presupuesto ampliado evita reiniciar por una demora transitoria.
Readiness TCP de Mongo evita crear un mongosh costoso en cada probe; el despliegue verifica además la conexión autenticada.
`maxUnavailable: 0`, surge 1, minReady 5 s; preStop 5 s permite propagar retirada de endpoints;
Uvicorn drena hasta 25 s y Kubernetes concede 40 s. El PDB conserva una réplica durante disrupciones voluntarias;
no protege frente a todas las fallas ni convierte Mongo en HA.

## Ejecuciones y evidencia

```bash
OUT=backend/audits/evidencias/mi-ejecucion
bash backend/audits/k8s/registrar_entorno.sh "$KUBE_CONTEXT" "$OUT/entorno"
python3 backend/audits/k8s/ensayar.py --context "$KUBE_CONTEXT" --caso resiliencia --out "$OUT/resiliencia"
# Otra imagen REAL distinta y accesible/cargada, no volver a etiquetar la misma:
python3 backend/audits/k8s/ensayar.py --context "$KUBE_CONTEXT" --caso rollout --imagen "$REPO:OTRO_SHA40" --out "$OUT/rollout"
python3 backend/audits/k8s/ensayar.py --context "$KUBE_CONTEXT" --caso hpa --out "$OUT/hpa"
```

El generador de continuidad usa 16 clientes y HTTP entre pods. Guarda peticiones sin encabezados ni tokens,
comandos con timestamps, recursos y comprobación de tres eventos conocidos antes/después.
Una ejecución con errores termina fallida; crear archivos o un HPA no equivale a demostrar el extra.
Para repetir una caída de API a cero hay que retirar temporalmente el HPA en el entorno aislado, pues lo restauraría a dos.
Usar los escenarios de Kevin y restaurar después las réplicas y el HPA; nunca eliminar todos los pods por selector.
Para Mongo caída/alerta se reutiliza el ensayo de Juan Felipe con `MONGO_STS=audits-mongo` y su token de prueba,
solo con este kubeconfig aislado. No se borran PVCs. El reporte distingue Mongo de una dependencia HTTP de otro equipo.

## CI y compatibilidad

`ci/render.sh --sha SHA40` consume esta misma base; `--perfil smoke` añade únicamente Mongo efímero,
namespace y política de imagen candidata del humo de Emiliano. Los YAML antiguos exclusivos se retiraron
para evitar divergencia; `kubernetes/audits/levantar_metricas_audits.sh` redirige al despliegue del módulo.
Los scripts nuevos exigen contexto explícito. Los comandos históricos del README anterior son referencia del parcial,
no el procedimiento de la entrega final. No aplicar el antiguo YAML eliminado.
Pruebas: `poetry run ruff check app tests k8s/*.py` y `poetry run pytest --cov=app --cov-fail-under=70`;
Mongo de integración debe ser temporal (`MONGO_TEST_URI`), nunca la base histórica.
