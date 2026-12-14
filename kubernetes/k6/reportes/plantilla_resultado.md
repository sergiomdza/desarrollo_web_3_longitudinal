# Resultado de prueba K6

## Identificación

- Fecha y hora UTC:
- Commit probado:
- Tipo de prueba: carga normal / resiliencia de auditorías
- Test ID de Grafana:
- Directorio de evidencia:

## Máquina y clúster

- Sistema operativo y versión:
- CPU física del host:
- Memoria física del host:
- CPU asignada a Docker:
- Memoria asignada a Docker:
- Versiones de Kind y Kubernetes:
- Nodos del clúster:

## Perfil ejecutado

- Endpoints y operaciones:
- Datos variables utilizados:
- VUs máximos:
- Calentamiento:
- Rampa:
- Duración sostenida:
- Descenso:

## SLO y resultado

| SLO | Umbral | Medición | Resultado |
|---|---|---|---|
| Latencia p95 | Menor a 1.000 ms | Pendiente | Pendiente |
| Respuestas HTTP 5xx | Menos de 1% | Pendiente | Pendiente |

| VUs sostenidos | p95 observado | Tasa 5xx | Resultado de ambos SLO |
|---:|---:|---:|---|
| 10 | Pendiente | Pendiente | Pendiente |
| 30 | Pendiente | Pendiente | Pendiente |
| 50 | Pendiente | Pendiente | Pendiente |

- Primer nivel de carga que incumplió un SLO:
- Fase exacta del perfil:

## Recursos y diagnóstico

| Servicio/pod | CPU observada | Memoria observada | Request/límite configurado |
|---|---|---|---|
| Notificaciones | Pendiente | Pendiente | 100m/500m, 128Mi/512Mi |
| Auditorías | Pendiente | Pendiente | No configurado |

- Recurso que se saturó primero:
- Evidencia de Grafana:
- Evidencia de logs:
- Causa del cuello de botella:
- Corrección aplicada:
- Resultado de la repetición:

## Resiliencia de auditorías

- Respuesta durante la caída:
- Confirmación de que la mutación no se persistió:
- Réplicas originales y restauradas:
- Respuesta tras la recuperación:
- Evidencia:

## Conclusión

Pendiente de completar con valores medidos. No marcar los SLO como cumplidos
sin revisar las métricas y logs de la ejecución.
