# Entrega de API y MongoDB

Responsable: Eliam. Rama: `equipo_1_final`.

## Para Kevin

1. Leer `docs/api_mongodb.md`: el catálogo y los nombres ya están implementados.
2. El modelo de entrada es `app.models.AuditoriaCreate`; la respuesta es
   `AuditoriaEvento`; el listado es `PaginaAuditorias`.
3. Usar la definición publicada por la app en `/openapi.json` para construir y
   versionar `contrato/openapi.yaml`, comprobando su correspondencia. No existe
   todavía un contrato YAML terminado en esta entrega: esa es tu parte.
4. Integrar credenciales verificadas mediante `Principal` en `app/dependencies.py`.
   El control GET, POST, actor y origen ya está conectado a los endpoints. Mientras
   no haya verificador, la API rechaza el acceso; no habilitar un bypass para los emisores.
5. Implementar la correlación X-Request-Id y los tres simuladores según el contrato.
   No se necesita modificar la persistencia para registrar Usuarios.

Ejemplos adicionales de cuerpo (completar UUID/fecha válidos y actor verificable):

```json
{
  "id_evento": "ac4bf134-2046-4b47-b32c-9b68b6e2a3de",
  "modulo": "usuarios",
  "accion": "cambiar_rol",
  "actor_id": "administrador-1",
  "recurso_id": "usuario-2",
  "fecha": "2026-12-11T17:00:00Z",
  "detalles": {"antes": {"rol": "Usuario"}, "despues": {"rol": "Mod"}}
}
```

```json
{
  "id_evento": "064622c8-5290-461b-a966-28c2f33c6b36",
  "modulo": "prestamos",
  "accion": "devolver",
  "actor_id": "encargado-1",
  "recurso_id": "prestamo-3",
  "fecha": "2026-12-11T18:00:00Z",
  "detalles": {
    "solicitante_id": "usuario-2",
    "productos_ids": ["producto-1", "producto-2"],
    "antes": {"estado": "prestado"},
    "despues": {"estado": "completado"}
  }
}
```

Estos datos son ejemplos del contrato, no eventos reales ni credenciales válidas.

## Para Emiliano

Las dependencias de pruebas están en el grupo `dev` y su lockfile está actualizado.
Hay pruebas unitarias y de integración separadas por el marcador `integration`.
El script `scripts/probar_api_mongo.sh` ejecuta Mongo desechable y la suite completa
con cobertura mínima del 70 %. El reporte XML se genera como `coverage.xml`,
ignorado por Git. No es necesario un proveedor real de autenticación para probar
la lógica: los fixtures de identidad son exclusivos de tests.

No se modificó el workflow, no se publicaron imágenes ni se hizo commit. La
validación de CI/CD y las evidencias de Actions siguen siendo tu responsabilidad.

## Para Juan Ake

La inicialización es `python -m app.schema`. La imagen actual copia `app/`, por lo
que el módulo de preparación queda incluido sin otro entrypoint. Usa variables
Mongo en ConfigMap/Secret y prepara esquema antes del tráfico de eventos nuevos.
`crear_auditorias.sh` ejecuta la inicialización en el deployment de API o local con
`--local`; no genera semillas ni borra históricos. Ver índices y costos en la guía.

No se cambiaron manifiestos, réplicas, recursos, probes ni servicios compartidos.
`/health` mantiene su significado anterior; las pruebas en Mongo efímero no son
un despliegue ni una medición SLO del clúster del equipo.

## Para Juan Felipe

La instrumentación HTTP y el formateador se conservan. Los puntos de éxito,
reintento, conflicto, validación y error de persistencia se describen en la guía.
No contar `nuevo: false` como una nueva auditoría. Las métricas de negocio,
dashboard, alerta, contexto request_id y runbook se añaden en sus partes.

## Alcance cerrado y alcance posterior

API de eventos, filtros, consulta individual, Mongo, esquema/índices, compatibilidad
histórica y pruebas son esta entrega. La validación JWT del proveedor, emisores,
OpenAPI YAML, CI/CD, Kubernetes final, SLO/carga, métricas de negocio y evidencias
integradas no se declaran terminados por estos cambios.

La base de datos del usuario y los servicios existentes no se usan como destino
de pruebas ni se migran automáticamente. El script de preparación está disponible
para aplicarlo en el entorno elegido por el equipo junto con la nueva imagen.

## Verificación de esta entrega

Ejecución local del 11 de diciembre de 2026 con Python 3.14.4 y MongoDB 7.0
en un contenedor aislado, sin usar volúmenes ni bases del proyecto:

```text
bash scripts/probar_api_mongo.sh -q
78 passed
Cobertura total de app/: 92.64 %
```

Se verificaron las nueve combinaciones de eventos, consultas y filtros, protección
de acceso, reintentos concurrentes, conflictos, validador e índices reales,
compatibilidad histórica e inicialización repetible por CLI. La suite incluye
30 inserciones simultáneas del mismo evento y 16 peticiones concurrentes, además
de una prueba de unicidad nativa antes de índices secundarios. El inicializador
se ejecutó dos veces sobre una base de pruebas sin insertar semillas.

`poetry check`, la sintaxis Bash y `git diff --check` pasaron. Se comprobó que la
instrumentación HTTP anterior y `logging_config.py` permanecen intactos. La
respuesta de validación omite valores de entrada para mantener JSON válido y
evitar exponer el cuerpo del evento. Se observó un aviso de deprecación de la
biblioteca de TestClient respecto a httpx; no hubo pruebas fallidas.

Esta ejecución no acredita carga/SLOs, despliegue del clúster ni autenticación con
Usuarios real. Los contenedores desechables de esta verificación se retiraron;
no se alteraron los servicios ya levantados ni se creó un commit.
