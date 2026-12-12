# API y persistencia de Auditorías

Responsable: Eliam. Esta entrega cubre el dominio, las rutas, MongoDB y sus pruebas.
La autenticación del proveedor, el contrato OpenAPI versionado, los emisores,
CI/CD, despliegue final y dashboard se integran en las siguientes partes.

## Eventos admitidos

| Módulo | Acciones |
|---|---|
| `usuarios` | `crear`, `eliminar`, `cambiar_rol` |
| `productos` | `crear`, `modificar`, `eliminar` |
| `prestamos` | `solicitar`, `aprobar`, `devolver` |

`productos` corresponde al catálogo de Categorías y Ubicaciones del documento.
No se crean cuentas, productos ni préstamos en esta API: se registra el resultado
de operaciones confirmadas en los sistemas emisores. Un préstamo puede relacionar
varios productos; sus identificadores se incluyen en `detalles`.

## POST /auditorias

Cuerpo obligatorio, sin campos adicionales:

```json
{
  "id_evento": "5193d262-298c-4c76-9994-7c450b31f902",
  "modulo": "productos",
  "accion": "crear",
  "actor_id": "usuario-123",
  "recurso_id": "producto-456",
  "fecha": "2026-12-11T10:00:00-06:00",
  "detalles": {
    "despues": {"nombre": "Proyector", "estado": "disponible"}
  }
}
```

| Campo | Validación |
|---|---|
| `id_evento` | UUID del emisor, estable por operación, conservado al reintentar. |
| `modulo` | Uno de los tres módulos de la tabla. |
| `accion` | Compatible con el módulo. |
| `actor_id` | Texto no vacío, hasta 200 caracteres; coincide con la identidad validada. |
| `recurso_id` | Texto no vacío, hasta 200 caracteres; convertir IDs numéricos a texto. |
| `fecha` | Fecha con zona horaria. Se normaliza a UTC y milisegundos. |
| `detalles` | Objeto JSON no vacío, hasta 64 KiB en BSON y 20 niveles de anidamiento. |

En los detalles se rechazan números no finitos, enteros fuera del rango BSON y
claves vacías, con puntos, caracteres nulos o que empiecen por `$`. Las claves se
validan también dentro de listas. No enviar contraseñas, tokens o datos personales
innecesarios. Los límites controlan datos aceptados por el modelo; el límite del
cuerpo HTTP antes de parsearlo corresponde a la configuración de entrada del
entorno y no se sustituye por esta validación.

Convención recomendada, sin acoplar Auditorías a los modelos de cada equipo:

- Crear: snapshot `despues` del recurso creado.
- Modificar o cambiar rol: `antes` y `despues` con los valores pertinentes.
- Eliminar: snapshot `antes`, capturado antes de borrar y emitido al confirmar.
- Solicitar/aprobar/devolver: ID del solicitante, lista de productos, estados y
  fechas relevantes. El actor es quien ejecuta la acción, no necesariamente el solicitante.

El servidor agrega `id` (UUID), `registrada_en` (UTC, milisegundos) y
`version_esquema: 2`. La respuesta incluye el evento completo y nunca `_id`.
La fecha del evento puede ser anterior a la recepción: no se reemplaza al reintentar.

### Estados

| Estado | Significado |
|---|---|
| `201` | Evento nuevo, confirmado en MongoDB. |
| `200` | Mismo evento y mismos datos ya registrados; devuelve el registro original. |
| `401` | No hay identidad autenticada. |
| `403` | Falta permiso, no coincide el actor o no se autorizó el módulo de origen. |
| `409` | `(modulo, id_evento)` ya existe con otros datos. |
| `422` | Cuerpo, filtro, formato o combinación módulo/acción inválida. |
| `503` | MongoDB no disponible o verificador de autenticación aún no integrado. |

El índice único parcial `idx_evento_unico` protege `(modulo, id_evento)` para
`version_esquema: 2`. También se asigna un `_id` determinista interno por módulo
y UUID de evento, protegido por el índice nativo de MongoDB aun antes de preparar
los índices secundarios. La inserción es atómica: no se comprueba existencia y luego
se inserta sin protección. Un DuplicateKeyError consulta el evento original;
solo datos iguales se consideran reintento. Un fallo de otro índice no se disfraza
de éxito. Dos módulos pueden usar el mismo UUID de evento sin colisionar.

La deduplicación admite varias réplicas y reintentos tras perder la respuesta.
El UUID de auditoría y ambas fechas del primer registro se mantienen. No garantiza
la entrega desde el emisor: cada equipo debe conservar y reintentar su evento,
idealmente junto con el cambio mediante outbox si su persistencia lo permite.

## GET /auditorias

Requiere `AUDITORIAS:GET`. Parámetros opcionales y combinables:

| Parámetro | Tipo / límite |
|---|---|
| `modulo` | `usuarios`, `productos`, `prestamos` |
| `actor_id` | Texto no vacío de hasta 200 caracteres |
| `accion` | Acción del catálogo; compatible con `modulo` si se envían ambos |
| `limit` | Entero entre 1 y 100; por defecto 50 |
| `offset` | Entero entre 0 y 100000; por defecto 0 |

Ejemplo: `/auditorias?modulo=productos&actor_id=usuario-123&accion=crear&limit=20&offset=0`.

```json
{"items": [], "total": 0, "limit": 20, "offset": 0}
```

Sin coincidencias devuelve `200` con `items: []`, no `404`. `total` es el conteo
del filtro antes de paginar. Se filtra y pagina en MongoDB. Orden: `fecha DESC`,
`id DESC` como desempate estable. En una base que recibe inserciones entre páginas,
la paginación por offset no es un snapshot transaccional; el total y la página se
obtienen con operaciones separadas. Para grandes recorridos posteriores se puede
acordar cursor con el dueño del contrato; no está incluido en esta versión.

## GET /auditorias/{id}

Requiere `AUDITORIAS:GET`. `id` es el UUID de auditoría retornado por POST,
no el `id_evento`. ID mal formado: `422`; UUID válido inexistente: `404`.
Los eventos v2 no tienen PUT ni DELETE: ambas operaciones responden `405`.

## Integración de seguridad con Kevin

`app/dependencies.py` expone:

```python
@dataclass(frozen=True)
class Principal:
    actor_id: str
    permisos: frozenset[str]
    modulos: frozenset[Modulo] = frozenset()
```

El adaptador de autenticación deberá verificar firma, vigencia y condiciones del
proveedor y asignar **del lado servidor** un `Principal` a
`request.state.audits_principal`. No basta decodificar el JWT ni copiar headers del
cliente. El actor debe provenir de una identidad verificable; si el emisor opera
como servicio con delegación, Kevin debe validar ese vínculo antes de construirlo.
Los catálogos de permisos del proveedor deben mapearse explícitamente a:

- `AUDITORIAS:GET`: consultar cualquier actor, según la imagen.
- `AUDITORIAS:POST`: registrar eventos del actor y módulos autorizados.
- `AUDITORIAS:PUT` y `AUDITORIAS:DELETE`: solo compatibilidad histórica.

La API falla cerrada mientras el verificador no esté integrado: sin credencial
responde `401`; con una credencial que nadie verificó responde `503`. No hay usuario
administrador automático, token de ejemplo aceptado ni bandera para anular la
seguridad. Las pruebas usan `dependency_overrides` únicamente dentro de fixtures
que se limpian al terminar. No trasladar esos overrides a la aplicación desplegada.

La integración con Usuarios real, autenticación entre módulos y X-Request-Id son
trabajo de Kevin; estos puntos de conexión no se presentan como esa integración
terminada. `/`, `/health`, `/metrics` y documentación técnica no exigen identidad.

## Compatibilidad del Proyecto 1

Los documentos `{id: int, nombre, usuario, fecha}` permanecen en la misma colección,
sin cambios ni valores de módulo inventados. No aparecen como eventos v2 porque
no contienen los datos necesarios para atribuir un origen o recurso.

Su CRUD permanece disponible, marcado obsoleto en OpenAPI:

| Método | Ruta |
|---|---|
| GET / POST | `/legacy/auditorias` |
| GET / PUT / DELETE | `/legacy/auditorias/{id_entero}` |

GET de lista admite `limit`/`offset` para evitar una descarga sin límite. El JSON
del CRUD histórico conserva sus campos. Los IDs históricos son enteros BSON de
32 bits positivos. La creación exige que `usuario` coincida con la identidad.
Actualización y borrado requieren sus permisos específicos y un filtro que excluye
eventos v2. Ninguna edición cambia el tipo de documento.

**Cambio de rutas intencional:** los clientes viejos deben cambiar el prefijo de
`/auditorias` a `/legacy/auditorias`. La ruta principal usa el contrato nuevo y su
lista ahora es paginada. No se eliminó la funcionalidad CRUD ni sus datos; se separó
para evitar confundir esquemas y permitir el nuevo contrato estable. No ejecutar
el antiguo seed que reemplazaba registros por ID.

## Esquema e índices

`app/schema.py` es la fuente del validador y los índices. La colección acepta
el formato histórico sin `version_esquema` o el evento completo con versión 2.
El validador comprueba tipos, obligatoriedad y combinación módulo/acción. Los
límites detallados de JSON/BSON se aplican en la API; una cuenta con acceso directo
a MongoDB no pasa por esa validación de aplicación.

Índices:

- `idx_id_unico`: ID único compartido; enteros históricos y UUID en texto pueden coexistir.
- `idx_evento_unico`: par módulo/evento único solo para v2; no colisiona con históricos sin esos campos.
- `idx_eventos_fecha_id`: lista global v2 ordenada.
- `idx_eventos_modulo_fecha_id`, `idx_eventos_actor_id_fecha_id`,
  `idx_eventos_accion_fecha_id`: filtros individuales seguidos del orden.
- `idx_eventos_filtros_fecha_id`: versión, módulo, actor, acción, fecha e ID para el filtro combinado.

La igualdad precede a los campos de orden en los índices. Las combinaciones
parciales pueden usar un índice individual y filtrar el resto; no se crean todas
las permutaciones. Cada índice aumenta el costo de escritura. Juan Ake debe medir
con carga si conviene ajustar alguno y conservar comparación antes/después.
La prueba de integración usa explain con el índice combinado y verifica ausencia
de un SORT bloqueante; no se presenta como un benchmark de producción.

Preparación local (desde `backend/audits`, variables configuradas):

```bash
poetry install --no-root
poetry run python -m app.schema
# Equivalente:
bash crear_auditorias.sh --local
```

En Kubernetes, después de desplegar la imagen que incluye este código:

```bash
bash crear_auditorias.sh
```

El wrapper ejecuta Python en `deployment/audits-api`, namespace `proyecto-final`.
Se puede configurar `NAMESPACE` y `AUDITS_DEPLOYMENT`. No necesita Python/mongosh
dentro del pod de Mongo. A diferencia del script antiguo, se ejecuta después de
desplegar la API, antes de enviar tráfico de eventos nuevos.

La operación crea la colección si falta, crea índices y aplica `collMod`. Puede
repetirse: no inserta ejemplos, no actualiza documentos, no borra ni hace upserts.
Los índices existentes compatibles se conservan. Si hay datos duplicados que
impiden un índice único, falla y no decide qué registro eliminar. Respaldar antes
de modificar configuración en un entorno compartido y revisar el error con el
responsable; las pruebas solo usan bases aleatorias descartables.

## Conexión, fallas y salud

Variables obligatorias: `MONGO_URI`, `MONGO_DB`, `MONGO_COLLECTION`.
`MONGO_TIMEOUT_MS`: 100 a 30000 ms, por defecto 5000. Conexión, selección, socket y
operación tienen límites finitos. Se confirma escritura con `w=majority`; en un
Mongo standalone esto no crea réplicas ni alta disponibilidad.

Una excepción PyMongo se transforma en `503` con `detail` claro y el handler JSON
existente. El error original queda en un único log. Los errores de entrada son
`422`, con localización/tipo/motivo sin devolver payload ni objetos de excepción.

`/health` conserva su semántica anterior: comprueba que responde el proceso, no
que Mongo está disponible. No se cambia sin coordinar con Juan Ake la diferencia
entre reiniciar un proceso y esperar por una dependencia. La disponibilidad real
de persistencia se comprueba mediante operaciones y sus métricas/logs.

## Puntos para observabilidad

El router emite `Auditoría creada` después de confirmar inserción, con ID, módulo,
acción y `nuevo: true`. Un reintento emite `Auditoría ya registrada` con `nuevo:
false`. Conflictos, validaciones y fallas de Mongo tienen su evento de log. Esto
permite a Juan Felipe añadir contadores en los puntos correctos sin contar un
reintento como otro evento ni registrar éxito antes de persistir.

La instrumentación Prometheus, sus histogramas/labels, exclusiones y el formateador
JSON se conservan. No se agregaron métricas de negocio: corresponden a Juan Felipe.
No usar actor, ID de evento o ID de auditoría como labels de métricas.

## Pruebas reproducibles

Desde `backend/audits`:

```bash
poetry install --no-root
poetry run pytest -m 'not integration' --cov=app --cov-report=term-missing --cov-fail-under=70
bash scripts/probar_api_mongo.sh
```

El segundo comando de prueba levanta Mongo `7.0` desechable, ejecuta toda la suite
y retira solo su contenedor al salir. No comparte volúmenes ni bases existentes.
Para un Mongo de pruebas ya disponible, configurar `MONGO_TEST_URI` y ejecutar:

```bash
poetry run pytest --cov=app --cov-report=term-missing --cov-report=xml --cov-fail-under=70
```

La suite crea una base con nombre aleatorio `audits_test_<uuid>` y la elimina al
terminar. No usa ni borra la base indicada en el path de la URI. Sin
`MONGO_TEST_URI`, las pruebas marcadas `integration` se omiten explícitamente.
No presentar esa ejecución parcial como verificación real de Mongo.

Se comprueban las nueve combinaciones, filtros y orden, errores, permisos, BSON,
migración repetible, históricos y concurrencia. Una prueba lanza 30 inserciones
sobre repositorios independientes y otra 16 peticiones concurrentes a la app
ASGI; Mongo confirma un único evento. Estas son pruebas funcionales, no la carga
formal con SLOs del proyecto, que preparará Emiliano y ejecutará Juan Ake.
