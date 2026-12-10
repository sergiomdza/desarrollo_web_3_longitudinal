# Integración de Productos y Préstamos con Auditorías

Esta entrega implementa **únicamente la recepción y creación de auditorías**.
Cada backend debe enviar un evento después de confirmar su propia operación.
Auditorías guarda el evento en su MongoDB; no consulta ni modifica las bases de
Productos, Préstamos o Usuarios. Los equipos pueden desarrollar sus emisores con
este contrato aunque sus operaciones de negocio todavía estén pendientes.

## Endpoint y configuración

```text
POST /auditorias
Content-Type: application/json
Authorization: Bearer <token del usuario que realizó la acción>
```

Dirección dentro del namespace `proyecto-final`:

```text
http://audits-service:8001/auditorias
```

Desde otro namespace:

```text
http://audits-service.proyecto-final.svc.cluster.local:8001/auditorias
```

Para probar desde la máquina local:

```bash
kubectl port-forward -n proyecto-final svc/audits-service 8001:8001
```

La dirección local será `http://localhost:8001/auditorias`. Cada equipo puede usar
`AUDITS_URL` como variable de configuración de su emisor; no existe una llamada
automática desde sus backends en esta entrega.

## Sesión y permisos

Auditorías valida **cada envío** con el endpoint existente `GET /auth/validate`
de Usuarios, con un timeout de 5 segundos. Acepta `Authorization: Bearer ...` o
la cookie `access_token` del login actual. Adapta internamente el token a la
cookie que Usuarios espera. No decodifica JWT sin validarlos ni comparte su clave.
El campo `usuario` se obtiene del `id` validado y debe corresponder a un usuario
con `activo: true`. No se permite enviarlo en el cuerpo.

Cada backend productor debe validar los permisos del usuario **antes de ejecutar
su operación de negocio**. El actor es quien crea/modifica/elimina, solicita,
aprueba o devuelve; no necesariamente el dueño del préstamo o su responsable.

El modelo actual de Usuarios solo retorna identidad, rol y estado activo: aún no
retorna los permisos por módulo descritos en el diagrama. Esta entrega valida la
sesión y el estado activo; no inventa permisos ni implementa autorización de
consulta. Auditorías tampoco puede comprobar que la operación enviada ocurrió:
el emisor debe ser el backend que confirmó el cambio, no una llamada del frontend.
Para impedir que clientes con sesión publiquen eventos falsos, la infraestructura
debe mantener la creación accesible solo a los backends (el Service actual es
ClusterIP); no publicar esta ruta directamente mediante un ingress de usuarios.

## Cuerpo del evento

| Campo | Tipo | Regla |
|---|---|---|
| `id_evento` | UUID en texto | Generarlo una vez por operación confirmada. Conservarlo para reintentos. |
| `modulo` | texto | `productos` o `prestamos`, en minúsculas. |
| `accion` | texto | Una de las acciones de la tabla siguiente, según el módulo. |
| `recurso_id` | texto | ID real del producto o préstamo afectado; convertir IDs numéricos a texto. |
| `fecha` | ISO 8601 con zona horaria | Momento del evento original, por ejemplo `2026-12-03T10:30:00-06:00`. |
| `detalles` | objeto JSON no vacío | Información suficiente del producto o préstamo para entender la operación. |

Todos los campos son obligatorios. Se rechazan campos adicionales, IDs vacíos,
fechas sin zona horaria, acciones ajenas al módulo y claves de detalles vacías,
con puntos, caracteres nulos o que comiencen por `$`, incluso dentro de listas.
`recurso_id` admite hasta 200 caracteres. Auditorías normaliza la fecha a UTC y a
milisegundos, la precisión de fechas de MongoDB.

No enviar contraseñas, cookies, tokens, claves privadas ni datos personales
innecesarios en `detalles`. El objeto admite estructuras y listas JSON; las formas
`antes` y `despues` de abajo son una convención para los equipos, no esquemas de
sus modelos actuales que Auditorías necesite importar.

## Eventos que debe enviar cada equipo

| Equipo | Operación confirmada | `modulo` | `accion` | Detalles recomendados |
|---|---|---|---|---|
| Productos | Agregar producto | `productos` | `crear` | `despues`: producto creado, código, nombre, categoría, ubicación y estado. |
| Productos | Modificar producto | `productos` | `modificar` | `antes` y `despues`: valores modificados. |
| Productos | Eliminar producto | `productos` | `eliminar` | `antes`: copia del producto antes de eliminarlo. |
| Préstamos | Solicitar préstamo | `prestamos` | `solicitar` | Usuario solicitante, IDs de todos los productos, aprobación y estado iniciales. |
| Préstamos | Aprobar préstamo | `prestamos` | `aprobar` | `antes` y `despues`: aprobación, estado, productos y fecha de aprobación. |
| Préstamos | Devolver préstamo | `prestamos` | `devolver` | Productos devueltos, estados anterior/nuevo y fecha de devolución/completado. |

Un préstamo puede incluir varios productos: enviar sus IDs en una lista dentro de
`detalles`; `recurso_id` sigue siendo el ID del préstamo. Para eliminar un
producto, capturar su información antes de borrarlo y publicar después de confirmar
el borrado. Una actualización de disponibilidad ejecutada por Productos puede
producir su propio evento `productos/modificar`, con un UUID distinto al evento
de Préstamos. No enviar auditorías de operaciones rechazadas o fallidas.

Las acciones de denegar o eliminar solicitudes quedan fuera de este contrato,
que cubre las seis acciones pedidas para auditoría en la imagen.

## Ejemplo de Productos

```bash
curl -i -X POST http://localhost:8001/auditorias \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${TOKEN}" \
  -d '{
    "id_evento": "5193d262-298c-4c76-9994-7c450b31f902",
    "modulo": "productos",
    "accion": "crear",
    "recurso_id": "producto-123",
    "fecha": "2026-12-03T10:30:00-06:00",
    "detalles": {
      "despues": {
        "codigo": "PROY-001",
        "nombre": "Proyector",
        "categoria": {"nombre": "Audiovisual"},
        "ubicacion": {"nombre": "Almacén"},
        "estado": "disponible"
      }
    }
  }'
```

## Ejemplo de Préstamos

```json
{
  "id_evento": "ac4bf134-2046-4b47-b32c-9b68b6e2a3de",
  "modulo": "prestamos",
  "accion": "aprobar",
  "recurso_id": "prestamo-456",
  "fecha": "2026-12-03T17:00:00Z",
  "detalles": {
    "solicitante_id": "usuario-12",
    "productos_ids": ["producto-123", "producto-789"],
    "antes": {"aprobacion": "pendiente", "estado": "solicitud"},
    "despues": {"aprobacion": "aprobado", "estado": "prestado"},
    "fecha_aprobacion": "2026-12-03T17:00:00Z"
  }
}
```

Los nombres de campos dentro de `detalles` son ejemplos de intercambio. El equipo
Préstamos debe mapear sus propios campos actuales (`id_activo`, `id_responsable`,
`approved_state`, `confirmation_state`, etc.) a información útil para la bitácora;
no tiene que renombrar su modelo para poder emitir una auditoría.

## Respuesta y reintentos

Primera recepción: `201 Created`. El servidor agrega `id` (UUID de la auditoría),
`usuario` (ID validado) y `registrada_en` (UTC de recepción):

```json
{
  "id": "7f94bf29-2904-49ce-8a4b-e70612c87141",
  "id_evento": "5193d262-298c-4c76-9994-7c450b31f902",
  "modulo": "productos",
  "accion": "crear",
  "recurso_id": "producto-123",
  "fecha": "2026-12-03T16:30:00Z",
  "detalles": {"despues": {"nombre": "Proyector", "estado": "disponible"}},
  "usuario": "id-validado-por-usuarios",
  "registrada_en": "2026-12-03T16:30:01Z"
}
```

| Estado | Significado | Acción del emisor |
|---|---|---|
| `201` | Se guardó una nueva auditoría. | Marcar evento como entregado. |
| `200` | El mismo evento ya estaba guardado. | Marcarlo como entregado; devuelve el registro original. |
| `401` | Sesión ausente, inválida o expirada. | Obtener sesión válida del mismo actor antes de reenviar. |
| `403` | Usuario inactivo o acceso rechazado por Usuarios. | Resolver el acceso; no reintentar indefinidamente. |
| `409` | El UUID del evento se reutilizó con datos o actor distintos. | Revisar el evento; no cambiar UUID para duplicar una operación. |
| `422` | Cuerpo inválido. | Corregir el contrato; no reintentar automáticamente. |
| `503` | Usuarios o MongoDB falló/no está disponible. | Conservar el evento y reintentar con espera incremental. |

La deduplicación usa el par `(modulo, id_evento)` como `_id` de MongoDB y su índice
único nativo, incluso con varias réplicas o llamadas simultáneas. Los reintentos
deben mantener exactamente el mismo cuerpo y el mismo actor, incluida `fecha`;
no regenerar UUID ni fecha por intento. Un timeout puede ocurrir después de que
MongoDB guardó el registro: reenviar el evento original es seguro.

Flujo recomendado para cada equipo:

1. Validar sesión y permisos y ejecutar la operación de negocio.
2. Guardar el evento pendiente junto con el cambio (patrón outbox si su base permite transacciones).
3. Enviar `POST /auditorias` desde el backend con una sesión vigente del actor.
4. Marcar entregado solo con `200` o `201`; conservar eventos pendientes ante fallos temporales.

Una llamada HTTP posterior al cambio, por sí sola, no garantiza entrega si el
backend se cae entre ambos pasos. La outbox y el mecanismo de reintento son
responsabilidad de los emisores y no se han implementado en sus archivos.
La validación actual necesita una sesión vigente del actor incluso en reintentos:
no atribuir un evento pendiente a una cuenta de servicio u otro usuario. Para
entrega autónoma después de expirar la sesión hará falta acordar autenticación
entre servicios que preserve una identidad de actor verificable.

## Preparación del servicio de Auditorías

Antes de enviar eventos nuevos a una colección existente, ejecutar:

```bash
cd backend/audits
bash crear_auditorias.sh
```

El script actualiza el validador para aceptar eventos nuevos y documentos
históricos del CRUD anterior. Conserva sus índices y no inserta ejemplos ni
reemplaza/elimina registros. Si no se actualiza el validador anterior, MongoDB
rechazará los eventos nuevos y la API devolverá `503`. No ejecutar el script viejo
sobre el esquema nuevo.

Variables del servicio:

| Variable | Valor |
|---|---|
| `MONGO_URI` | Conexión MongoDB (obligatoria). |
| `MONGO_DB` | Base de datos (obligatoria; despliegue actual: `DB_Proyecto`). |
| `MONGO_COLLECTION` | Colección (obligatoria; despliegue actual: `auditorias`). |
| `USERS_VALIDATE_URL` | Opcional; por defecto `http://users-service:8000/auth/validate`. Para desarrollo local apuntar al servicio Usuarios accesible desde la API. |
| `SERVICE_NAME`, `LOG_LEVEL` | Configuración existente de logs; se conserva. |

Arranque local con dependencias instaladas por Poetry:

```bash
poetry install --no-root
# Configurar MONGO_URI, MONGO_DB, MONGO_COLLECTION y USERS_VALIDATE_URL.
poetry run uvicorn app.main:app --host 0.0.0.0 --port 8001
```

La API no necesita que Productos o Préstamos estén disponibles para guardar el
evento. Sí necesita MongoDB preparado y Usuarios accesible. No se modifican los
backends de otros equipos ni se despliega automáticamente desde esta entrega.

## Alcance y observabilidad

El antiguo CRUD de ejemplo se reemplaza por recepción de eventos. La consulta por
usuario (`GET /auditorias/usuario/{usuario_id}`) se documenta en el README; no se
exponen otros filtros, PUT ni DELETE; los registros históricos permanecen en
MongoDB. Los clientes anteriores que enviaban `id`, `nombre`, `usuario` y `fecha`
deben adoptar el nuevo contrato. Se mantienen `/`, `/health`, `/docs` y `/metrics`.

No se altera el formateador JSON, la configuración de Alloy/Loki, la instrumentación
Prometheus ni el dashboard. Cada creación deja un log con `auditoria_id`, `modulo`
y `accion`, sin imprimir token ni detalles. Se mantienen los logs de validación y
fallos MongoDB. Los reintentos y errores de sesión también generan logs. Las
métricas siguen usando la ruta `/auditorias` y los códigos HTTP reales.

Pruebas, desde `backend/audits`:

```bash
poetry run python -m unittest discover -s tests -v
```

Cubren las seis acciones, validaciones, identidad, fechas UTC, reintentos,
conflictos, errores de dependencias, logs JSON y métricas a través de la app ASGI,
con dobles de MongoDB y Usuarios. La comprobación contra servicios desplegados
queda para el entorno de integración.
