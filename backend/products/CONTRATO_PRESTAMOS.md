# Contrato: cambio de estado de un producto (Productos → Préstamos)

Lo usa el equipo 4 (Préstamos) para marcar un producto como prestado cuando se
presta y como libre cuando se devuelve.

> El contrato formal (OpenAPI 3, versionado y verificado con un test) está en
> [`contrato/openapi.yaml`](contrato/openapi.yaml). Este archivo es el resumen
> que se le mandó al equipo 4; si no coinciden, manda el OpenAPI.

## Endpoint

```
PATCH http://<service-de-productos>/activos/{id}/estado
Content-Type: application/json
Authorization: Bearer <token>        (o la cookie access_token)
```

`{id}` es el `id` del producto que regresa `GET /activos`.

## Body

```json
{ "estado": "prestado" }
```

```json
{ "estado": "libre" }
```

Solo se aceptan `libre` y `prestado`.

## Respuestas

| Código | Cuándo                                                        | Body                                              |
| ------ | ------------------------------------------------------------- | ------------------------------------------------- |
| 200    | Se cambió el estado                                           | El producto completo, ya con el estado nuevo      |
| 401    | No viene token, o es inválido o está vencido                  | `{"detail": "No autenticado"}` o `{"detail": "Token inválido o vencido"}` |
| 403    | El usuario está inactivo o su rol no tiene permiso PUT/PATCH en PRODUCTOS | `{"detail": "Sin permiso de PRODUCTOS para PATCH"}` |
| 404    | No existe un producto con ese id                              | `{"detail": "Activo no encontrado"}`              |
| 409    | El producto ya está en ese estado (p. ej. prestar uno que ya está prestado) | `{"detail": "El activo ya está prestado"}`  |
| 422    | El body no trae `estado` o trae un valor distinto de `libre`/`prestado` | Error de validación de FastAPI          |
| 503    | El servicio de Usuarios no responde y no se pudo validar el token | `{"detail": "El servicio de usuarios no está disponible"}` |
| 502 / 503 / 504 | Auditoría respondió con error / no responde / tardó demasiado. El estado **no** cambia | `{"detail": "No se pudo registrar la operación en Auditoría; no se aplicó ningún cambio", "dependencia": "auditoria", "motivo": "respuesta_invalida" \| "sin_conexion" \| "timeout"}` |

Ejemplo de respuesta 200:

```json
{
  "id": "66f0d0b5e0f1d3d4ab12cd34",
  "codigo": "ACT-001",
  "nombre": "Laptop Lenovo",
  "categoria": { "nombre": "Tecnología", "descripcion": null },
  "ubicacion": { "nombre": "Almacén", "sede": "Mérida", "piso": null },
  "estado": "prestado",
  "valor_adquisicion": 1500.0,
  "descripcion": null
}
```

## Notas

- Manden el encabezado `X-Request-Id` con el id de su petición: lo usamos en
  nuestros logs, se lo pasamos a Auditoría y lo regresamos en la respuesta. Así
  una misma petición se puede seguir en Loki a través de los servicios. Si no lo
  mandan, generamos uno.
- Si dos préstamos intentan prestar el mismo producto al mismo tiempo, solo uno
  recibe 200; el otro recibe 409.
- Es una llamada por producto. Si un préstamo tiene varios productos, hay que
  llamar una vez por cada uno.
- Con un 409 al prestar, el producto no está disponible: el préstamo no debería
  continuar con ese producto.

## Preguntas para el equipo 4

1. ¿Nos mandan el token del usuario que pide el préstamo, o uno de servicio?
2. Si un préstamo tiene varios productos, ¿llaman una vez por producto?
