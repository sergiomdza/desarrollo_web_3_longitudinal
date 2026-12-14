# Reporte de pruebas de carga: Categorías & Ubicaciones (Equipo 2)

> Corrida del 13 de diciembre de 2026 en kind (cluster `web3`, 1 control-plane +
> 2 workers). Resultados completos en
> [`resultados/carga-20261213-191855/`](resultados/carga-20261213-191855):
> `k6.txt`, `resumen.json` y `top_pods.txt`. Los `____` que quedan son datos que
> solo se pueden leer en la máquina donde se corrió (specs) o capturas de Grafana.

| Dato              | Valor |
| ----------------- | ----- |
| Fecha             | 2026-12-13, 19:18–19:27 (hora de Mérida) |
| Quién la corrió   | Vladimir Gómez |
| Commit / imagen   | `ghcr.io/sergiomdza/categorias-ubicaciones:ecbc710` |
| Réplicas del API  | 2 (Deployment `categorias-ubicaciones-api`; el HPA no necesitó escalar) |
| requests / limits | CPU 100m / 500m · memoria 128Mi / 256Mi |
| Modo de Auditoría | `estricto` (ConfigMap `AUDITORIA_MODO`) |

## 1. Resumen

| SLO | Objetivo | Resultado con 20 VUs | ¿Se cumplió? |
| --- | -------- | ---------------------- | ------------ |
| Latencia de lecturas | p95 < 500 ms | p95 = 16.9 ms | ✅ |
| Latencia de escrituras | p95 < 1000 ms | p95 = 21.8 ms | ✅ |
| Errores 5xx | < 1 % | 0 % (0 de 7,794) | ✅ |
| Checks | > 99 % | 100 % (7,794 de 7,794) | ✅ |

**Conclusión en una línea:** con 20 VUs (~16 req/s) se cumplen los 4 SLOs con
mucho margen: la p95 queda ~30 veces por debajo del umbral y no hubo ni un error.
El punto de quiebre se mide con el modo `estres` (sección 5).

## 2. Máquina y entorno

| Dato | Valor | Cómo sacarlo |
| ---- | ----- | ------------ |
| Equipo | MacBook Air (Apple Silicon, arm64); modelo: ____ | Menú  → Acerca de esta Mac |
| CPU / núcleos | ____ | `sysctl -n machdep.cpu.brand_string; sysctl -n hw.ncpu` |
| RAM | ____ GB | `sysctl -n hw.memsize` (bytes) |
| Sistema operativo | ____ | `sw_vers` |
| CPU y memoria asignadas a Docker | ____ CPUs / ____ GB | Docker Desktop → Settings → Resources (o `docker info \| grep -E "CPUs\|Total Memory"`) |
| kind / Kubernetes | ____ / ____ | `kind version; kubectl version` |
| Nodos del cluster | ____ | `kubectl get nodes` |
| k6 | ____ | `k6 version` |
| Otros pods corriendo | ____ | `kubectl get pods -A --no-headers \| wc -l` |

> k6 corre en la misma máquina que el cluster: compite por CPU con los pods.
> Los números sirven para comparar entre corridas en esta máquina, no como la
> capacidad que tendría el servicio en producción.

## 3. Escenario

- Script: `carga/carga.js`, modo `carga`.
- Usuarios virtuales: 20. Cada VU piensa 0.5–1.5 s entre acciones.
- Fases: calentamiento 1 min → 5 VUs, rampa 2 min → ____ VUs, sostenida 5 min, bajada 30 s.
- Datos: 40 activos sembrados en `setup()`, 5 categorías, 5 ubicaciones
  en 2 sedes, 8 tipos de activo. Todo se borra en `teardown()`.

| Acción | Endpoint | Peso |
| ------ | -------- | ---- |
| Listar sin filtro | `GET /activos` | 15 % |
| Listar con filtro (estado, categoría, ubicación, nombre, código, combinados) | `GET /activos?...` | 25 % |
| Ver uno | `GET /activos/{id}` | 30 % |
| Crear | `POST /activos` | 8 % |
| Modificar | `PUT /activos/{id}` | 8 % |
| Cambiar estado (prestar/devolver) | `PATCH /activos/{id}/estado` | 8 % |
| Eliminar | `DELETE /activos/{id}` | 6 % |
| **Total** | 70 % lecturas · 30 % escrituras | 100 % |

## 4. Resultados de la prueba de carga (modo `carga`)

Copiar de `resultados/carga-<fecha>/k6.txt` (resumen al final).

| Métrica | Valor |
| ------- | ----- |
| Requests totales / por segundo | 8,108 / 15.8 req/s |
| Iteraciones | 7,794 |
| p50 / p95 / p99 lecturas | 7.9 / 16.9 / 22.3 ms |
| p50 / p95 / p99 escrituras | 10.8 / 21.8 / 25.4 ms |
| `errores_5xx` | 0 % |
| `http_req_failed` | 0 % (0 de 8,108) |
| `conflictos_estado` (409 esperados) | 275 |
| Código de salida de k6 | 0 (todos los SLOs cumplidos) |

Por endpoint (Grafana → panel *Latencia p95, por método y ruta*, o
`k6.txt` con `--summary-mode=full`):

| Endpoint | p95 (ms) | req/s | Errores |
| -------- | -------- | ----- | ------- |
| `GET /activos` | ____ | ____ | ____ |
| `GET /activos/{activo_id}` | ____ | ____ | ____ |
| `POST /activos` | ____ | ____ | ____ |
| `PUT /activos/{activo_id}` | ____ | ____ | ____ |
| `PATCH /activos/{activo_id}/estado` | ____ | ____ | ____ |
| `DELETE /activos/{activo_id}` | ____ | ____ | ____ |

**Capturas** (en `carga/evidencias/`):

- [ ] `k6_carga.png`: el resumen de k6 con los thresholds en ✓/✗.
- [ ] `grafana_carga.png`: dashboard *Categorías & Ubicaciones* durante la carga sostenida
      (filas SLOs y Dependencias, rango de tiempo de la prueba).
- [ ] `top_pods_carga.png` o `resultados/carga-<fecha>/top_pods.txt`.

## 5. ¿Con cuánta carga dejan de cumplirse? (modo `estres`)

Copiar del resumen de `resultados/estres-<fecha>/k6.txt`: hay un threshold por
etapa, así que se ve en qué número de VUs aparece la primera ✗. La CPU sale de
`top_pods.txt` en los mismos minutos (cada etapa dura 2 min).

| VUs | p95 lecturas (ms) | p95 escrituras (ms) | 5xx (%) | req/s aprox. | CPU por pod del API | CPU Mongo | CPU Usuarios | CPU Auditoría |
| --- | ----------------- | ------------------- | ------- | ------------ | ------------------- | --------- | ------------ | ------------- |
| 20  | ____ | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 40  | ____ | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 60  | ____ | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 80  | ____ | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 100 | ____ | ____ | ____ | ____ | ____ | ____ | ____ | ____ |
| 120 | ____ | ____ | ____ | ____ | ____ | ____ | ____ | ____ |

**Punto de quiebre:** los SLOs dejan de cumplirse con ____ VUs (≈ ____ req/s).
El primero en romperse es ____.

## 6. ¿Qué se satura primero?

Marcar cuál y con qué evidencia. Cómo distinguirlos:

| Candidato | Señal de que es el cuello de botella | Dónde verlo |
| --------- | ------------------------------------ | ----------- |
| CPU del pod del API | CPU del pod pegada a su limit (o a 1 núcleo, porque Uvicorn corre con 1 worker) mientras sube la latencia de **todas** las rutas | `top_pods.txt`; `kubectl top pods -n proyecto-final -l app=categorias-ubicaciones` |
| MongoDB | CPU del pod `mongo-0` alta; las lecturas suben más que la latencia de las dependencias; empeora mucho `GET /activos` sin filtro | `top_pods.txt` (fila `mongo-0`) |
| Usuarios | La p95 de las llamadas a `usuarios` crece igual que la p95 total (cada request valida el token) | Panel *Latencia p95 de las llamadas, por destino*: `histogram_quantile(0.95, sum by (le, destino) (rate(dependencia_llamada_duracion_seconds_bucket{app="categorias-ubicaciones"}[1m])))` |
| Auditoría | Solo suben las escrituras; aparecen `timeout` o reintentos | `sum by (destino, resultado) (rate(dependencia_llamadas_total{app="categorias-ubicaciones"}[1m]))` |

**Lo que se saturó primero:** ____

**Evidencia:** ____ (captura de Grafana/top en el punto de quiebre)

## 7. Datos para los requests/limits (para Alejandro García)

De `top_pods.txt` de la prueba `carga` (por pod del API, no la suma de las réplicas):

| Momento | CPU (millicores) | Memoria (Mi) |
| ------- | ---------------- | ------------ |
| En reposo (antes de la prueba) | 3 | 47 |
| Promedio en toda la prueba (calentamiento, rampa y sostenida) | 33 | 47 |
| Pico en la carga sostenida | 83 | 48 |
| Pico en el modo estrés (antes del quiebre) | ____ | ____ |

Dependencias en la misma corrida (por pod): Usuarios 21m prom / 32m pico, 142 Mi;
Mongo 23m / 29m, 203 Mi; Auditoría 9m / 12m, 64 Mi. Ninguna se acercó a saturarse.

**Conclusión para los requests/limits:** se confirman `100m / 500m` de CPU y
`128Mi / 256Mi` de memoria. El pico de 83m por pod queda dentro del request más
el margen, y la memoria (48 Mi) no crece con la carga.

Sugerencia de criterio: `requests` ≈ promedio de la carga sostenida (lo que el
pod necesita normalmente, para que el scheduler reserve eso), `limits` ≈ pico ×
1.5 de margen. Si el limit de CPU queda por debajo del pico del estrés, el pod se
estrangula (throttling) y sube la latencia antes de tiempo.

## 8. [EXTRA] Auditoría caída (`auditoria_caida.sh`)

Línea de tiempo (de `resultados/auditoria_caida-<fecha>/eventos.txt`):

| Hora | Evento |
| ---- | ------ |
| ____ | inicio de k6 |
| ____ | Auditoría → 0 réplicas |
| ____ | Auditoría → ____ réplicas |
| ____ | fin de k6 |

| Métrica | Valor | Esperado |
| ------- | ----- | -------- |
| `errores_no_controlados` | ____ % | < 1 % (ningún 500) |
| `escrituras_sin_auditoria` (503/504/502 controlados) | ____ | > 0 mientras Auditoría estuvo abajo |
| p95 de lecturas | ____ ms | < 500 ms (no dependen de Auditoría) |
| ¿Las escrituras volvieron a 2xx después de subirla? | sí / no | sí |
| ¿Se disparó la alerta de 5xx en Grafana? | sí / no, a las ____ | sí, unos minutos después de bajarla |

Capturas: `grafana_auditoria_caida.png` (filas SLOs y Dependencias, con la caída
y la recuperación) y el resumen de k6.

## 9. [EXTRA] Cuello de botella corregido: antes y después

| | Antes | Después |
| --- | --- | --- |
| Cambio aplicado | — | ____ (p. ej. índice en `estado` y `categoria.nombre`) |
| VUs | ____ | ____ (los mismos) |
| p95 lecturas | ____ ms | ____ ms |
| p95 escrituras | ____ ms | ____ ms |
| req/s | ____ | ____ |
| CPU Mongo | ____ | ____ |
| Punto de quiebre (modo estrés) | ____ VUs | ____ VUs |

Explicación: ____

## 10. Conclusiones

- Con la carga objetivo (20 VUs, 70 % lecturas / 30 % escrituras) el servicio
  cumple todos los SLOs con mucho margen y sin errores: p95 de 16.9 ms en lecturas
  y 21.8 ms en escrituras, frente a 500 ms y 1000 ms.
- Los 275 conflictos (409) son préstamos simultáneos del mismo activo: el PATCH
  atómico hizo que solo uno ganara cada vez, como se diseñó.
- Ninguna dependencia (Mongo, Usuarios, Auditoría) pasó de 32m de CPU: el
  margen está en el propio API, que el HPA puede escalar de 2 a 5 réplicas.
- Pendiente: el modo `estres` para encontrar el punto de quiebre (sección 5).
