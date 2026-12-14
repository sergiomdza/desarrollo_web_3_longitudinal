# Rendimiento y Kubernetes — reporte de cumplimiento

| Sección | Autor | Entorno |
|---|---|---|
| [Medición formal del 13/14-dic](#medición-formal-1314-dic-slo-acordado) | Emiliano | Apple M5 (más recursos) |
| [Mediciones exploratorias](#kubernetes-y-rendimiento--juan-ake) | Juan Ake | MacBook Air M2 |

La medición formal es la que responde las tres preguntas del documento del proyecto.

## Medición formal (13/14-dic, SLO acordado)

Las corridas del 14 de diciembre de 2026 están en UTC (en Mérida, 6 horas menos). Evidencias en
[`evidencias/emiliano_2026-12-13/k6/`](../evidencias/emiliano_2026-12-13/k6/).

**Entorno**:
- MacBook con Apple M5, 10 CPU, 24 GB.
- Docker Desktop 29.8.2 con 10 CPU y 7.75 GiB, compartido con otros contenedores del usuario que seguían en ejecución.
- Kind `kind-audits-emiliano` con un solo nodo, Kubernetes 1.36.4, levantado desde cero con `k8s/crear_kind.sh`, `desplegar.sh`, `observabilidad.sh` y `demo.sh`.
- k6 2.4.0 corre **dentro** del clúster (`MODO=cluster`) y comparte el nodo con la API, MongoDB y la observabilidad.

**Imagen medida**: `ef2fa0cf2a3913690e346eb000bd9f4f1f6b4f36`, construida localmente desde el commit. Incluye el cortocircuito de `app/disponibilidad.py`.

**Configuración**:
- API: 2 réplicas, HPA de 2 a 4 réplicas, requests 100m/96Mi, límites 500m/256Mi.
- MongoDB: una instancia, límites 1 CPU/512Mi.

**SLO**: `carga/slo/slos-v1.json` se pasó a estado `acordado` en el commit `f97fa36`, antes de la corrida, sin tocar las cifras.
- SLO-1: p95 de negocio menor a 300 ms.
- SLO-2: tasa 5xx menor a 1 %.

### 1. ¿Se cumplen los SLO? Sí, con la carga acordada

Perfil `base`: 40 rps, con 1 minuto de calentamiento, 2 de rampa y 10 sostenidos (01:29:52–01:42:53). La mezcla es de 60 % escrituras de los tres orígenes y 40 % lecturas, sobre una base de más de 20 000 documentos.

| Métrica | Resultado | Umbral |
|---|---|---|
| Peticiones HTTP | 27 160 | — |
| p95 de negocio, fase sostenida | **13.75 ms** | < 300 ms: cumple |
| Tasa 5xx | **0 %** | < 1 %: cumple |
| Errores de transporte | 0 % | — |
| Pico de API (por pod) | 69m CPU / 83Mi | límite 500m / 256Mi |
| Pico de MongoDB | 100m / 218Mi | límite 1 CPU / 512Mi |

Archivos: [base-formal](../evidencias/emiliano_2026-12-13/k6/base-formal/) (resumen, entorno y muestras de recursos). El dashboard de esa ventana está capturado en el documento de entrega.

### 2. ¿Con qué carga deja de cumplir? Entre 300 y 350 rps

Perfil `estres` (01:48:29–01:58:01): escalones de 15 s de rampa y 45 s sostenidos, de 50 a 600 rps. k6 corta la prueba cuando los 5xx pasan de 50 %.

| Escalón (rps) | Peticiones | p95 (ms) | 5xx | SLO |
|---|---|---|---|---|
| 50 | 2 250 | 39.21 | 0 % | cumple |
| 100 | 4 500 | 12.84 | 0 % | cumple |
| 150 | 6 750 | 12.83 | 0 % | cumple |
| 200 | 9 000 | 13.90 | 0 % | cumple |
| 250 | 11 250 | 15.18 | 0 % | cumple |
| 300 | 13 500 | 17.66 | 0 % | cumple |
| 350 | 15 812 | 961.97 | 2.17 % | **NO** |
| 400 | 33 951 | 2 726.41 | 65.0 % | NO |
| 450 | 52 221 | 2 516.25 | 88.1 % | NO |
| 500 | 21 189 | 725.92 | 93.5 % | NO (corte) |

**Último escalón que cumple: 300 rps** (7.5 veces la carga acordada). **Primer incumplimiento: 350 rps.**
A partir de 400 rps el número de peticiones supera la tasa nominal por los reintentos de los emisores simulados.
Archivos: [estres](../evidencias/emiliano_2026-12-13/k6/estres/).

### 3. ¿Qué se satura primero? MongoDB

Muestras de `kubectl top` cada 10 s ([recursos-pods.txt](../evidencias/emiliano_2026-12-13/k6/estres/recursos-pods.txt)):

| Componente | Pico | Límite | Momento |
|---|---|---|---|
| `audits-mongo-0` | **983m** / 351Mi | 1 CPU / 512Mi | 01:56:24 (ya 507–668m en el escalón de 350 rps) |
| cada pod `audits-api` | 432m / 89Mi | 500m / 256Mi | 01:57:45 |
| HPA `audits-api` | 2 → 3 (01:49:20) → 4 réplicas (01:51:21) | máx. 4 | — |

La secuencia observada:

1. MongoDB, que es una sola instancia, llega a su límite de CPU.
2. Las operaciones empiezan a superar `MONGO_TIMEOUT_MS`. Prometheus `auditorias_mongo_errores_total{tipo_error="NetworkTimeout"}` registró 5, 86 y 191 errores por minuto desde las 01:56.
3. Cada `NetworkTimeout` abre el cortocircuito 5 s y la API responde 503 inmediato (`CortocircuitoAbierto`, miles por minuto).

La API no llegó a su límite y la memoria nunca fue el problema. Las 2 réplicas que agregó el HPA tardaron en recibir tráfico, porque k6 reutiliza conexiones keep-alive con los pods originales.

**Qué mejoraría la capacidad**:
- Un replica set de MongoDB, o más CPU para él.
- Repartir las conexiones entre las réplicas de la API.

Agregar réplicas de la API, por sí solo, no ayuda.

### Experimento descartado: no abrir el corte por lentitud de MongoDB

Hipótesis: el corte por `NetworkTimeout` "amplificaba" unos pocos timeouts en miles de 503. Se cambió (commit `3f27d91`, con pruebas) y se repitió el mismo estrés con esa imagen ([evidencia](../evidencias/emiliano_2026-12-13/k6/estres-experimento-sin-corte-por-lentitud/)):

| Escalón | Con corte (ef2fa0c) | Sin corte por lentitud (3f27d91) |
|---|---|---|
| 300 rps | p95 17.66 ms, 0 % 5xx | p95 5 000 ms, 38.6 % 5xx |
| 350 rps | p95 961.97 ms, 2.17 % 5xx | p95 5 000 ms, 50.8 % 5xx |
| Errores de transporte, total | 0.069 % | 6.81 % |

La hipótesis era falsa. Abrir el corte **descarga** a MongoDB (load shedding): mientras está abierto, Mongo deja de recibir peticiones y se recupera. Sin el corte, las peticiones hacen cola hasta el timeout de 5 s. Se revirtió (commit `97de159`) y la imagen entregada es ef2fa0c. Sin el corte, el escalón de 200 rps también tuvo un p95 de 318 ms, posiblemente por el arranque de réplicas del HPA; no cambia la conclusión.

## Extras demostrados

### Cuello de botella corregido (antes/después): MongoDB caído durante la carga

Se usó el mismo perfil `continuo` (escrituras de los 3 orígenes y lecturas, unos 30–35 rps) mientras `probar_alerta_slo.sh` escalaba MongoDB a 0 réplicas y después lo restauraba.

| | Antes: imagen `5ea2f87`, sin cortocircuito | Después: imagen `ef2fa0c`, con cortocircuito |
|---|---|---|
| Peticiones HTTP | 21 516 | 27 129 |
| **Errores de transporte** (sin respuesta) | **54.28 %** | **0.011 %** |
| Tasa 5xx | 7.75 % | 66.89 % (503 controlado mientras Mongo estuvo caído) |
| Tráfico de lectura de la sonda con Mongo caído | 000: 23, 200: 2, 503: 6 | 200: 1, 503: 327 |
| La API vuelve a 200 después de restaurar Mongo | 7 s | 9 s |

**Causa**: pymongo es síncrono. Con Mongo caído, cada petición ocupaba un hilo del threadpool hasta el timeout. Los emisores reintentaban, los hilos se agotaban y el cliente veía conexiones colgadas en lugar de un error.

**Corrección** (`app/disponibilidad.py`, commit `ef2fa0c`): después de una falla de conectividad, durante `MONGO_CORTE_S` (5 s) las rutas de negocio responden 503 desde una dependencia `async` que no ocupa hilos. Cuando vence el plazo, la siguiente petición vuelve a probar Mongo.

Que la tasa 5xx sea mayor "después" es lo esperado: las peticiones ahora **reciben** un 503 controlado, con log ERROR y métrica, en lugar de quedarse sin respuesta.

Evidencias:
- [mongo-caido-antes](../evidencias/emiliano_2026-12-13/k6/mongo-caido-antes/) y [mongo-caido-despues](../evidencias/emiliano_2026-12-13/k6/mongo-caido-despues/).
- [Bitácora antes](../evidencias/emiliano_2026-12-13/mongo_caido_antes_alerta/) y [bitácora después](../evidencias/emiliano_2026-12-13/mongo_caido_despues_alerta/).

### Alerta ligada al SLO-2

La regla `audits-slo2-5xx` pasó por estos estados en las dos caídas:

| Caída | pending | firing | Normal |
|---|---|---|---|
| 1 | 01:08:02 | 01:10:03 | 01:13:02 |
| 2 | 01:19:34 | 01:21:34 | 01:24:55 |

Ver la [bitácora](../evidencias/emiliano_2026-12-13/mongo_caido_despues_alerta/resumen.md).

### HPA

Durante el estrés escaló de 2 a 4 réplicas. La subida y la bajada completas, y el rollout sin errores, están en la sección de Juan Ake.

---

## Kubernetes y rendimiento — Juan Ake

Ejecución local del 13–14 de diciembre de 2026 (UTC; Mérida UTC−6).
Base: `equipo_1_ord_juan`, commit `808ac6b1155517c6a22e06796feb5035f81854c5`.
Evidencias: [carpeta completa](../evidencias/juan_ake_2026-12-13/).
No se modificó la lógica de los otros integrantes ni el stack compartido.

### Alcance y condiciones

Estas mediciones son **exploratorias**. Cuando se hicieron, `carga/slo/slos-v1.json` seguía en estado
`propuesto` (se acordó después, antes de la medición formal de arriba); falta aprobación de Emiliano/Juan Felipe antes de una corrida formal.
Se conservaron sus umbrales: p95 de negocio <300 ms y respuestas 5xx <1 %.
Un error de transporte o un generador que no sostiene la tasa invalida una conclusión
sobre capacidad aunque el porcentaje HTTP 5xx parezca bajo. No se rebajaron umbrales.

MacBook Air M2, Mac14,2, ARM64, 8 CPU, 8 GiB físicos; macOS 26.6.2 (25G83).
Docker 29.8.0: 8 CPU y 4 GiB configurados (4 106 604 544 bytes efectivos).
Kind 0.33.0, Kubernetes 1.36.4 fijado por digest, un nodo en `kind-audits-juan-ake`.
El generador corre dentro del mismo nodo y comparte recursos con API, Mongo,
Prometheus, Grafana, Loki, Alloy y los tres simuladores. No es una prueba de producción.
Se pausaron los nodos del antiguo `web3`, conservando sus datos, y CISO Assistant
con autorización del usuario. Las muestras de host registran uso considerable de swap.

Imagen publicada de referencia: `6e6720beb8f7c146a8b81e13aee12ec8006b0d09`,
[Actions 49046310227](https://github.com/sergiomdza/desarrollo_web_3_longitudinal/actions/runs/49046310227).
Índice `sha256:91802c1f6e190e1508a0d6b3adddc80176c2e341d5a7af3bd0b51d0584cc4f15` (AMD64/ARM64).
Candidata usada en integración/carga: `808ac6b1155517c6a22e06796feb5035f81854c5`,
con cambios reales de observabilidad respecto a la anterior, construida localmente ARM64.
No se afirma que esa candidata esté publicada o tenga Actions multiarch aprobado.

### Configuración conservada

API: 2 réplicas, HPA mínimo 2/máximo 4, objetivo CPU 60 % de request 100m;
request memoria 96Mi, límites 500m/256Mi. En lecturas de continuidad cada API estuvo
aproximadamente entre 78–84Mi y 199–241m durante una muestra de carga mixta.
El límite CPU de 1 núcleo no mejoró la primera comparación: se conservó 500m.
Estos valores son una configuración local medida, no garantía de sostener 40 RPS.
El máximo 4 limita el consumo en el nodo pequeño; con 4 réplicas y surge 1
se puede reservar hasta 2,5 CPU y 1,25Gi de límites API, además de las dependencias.

Mongo: una instancia persistente, request 100m/192Mi, límites 1 CPU/512Mi,
PVC propio de 2Gi retenido. Una muestra registró 324m/147Mi.
No hay HA de Mongo ni tolerancia a pérdida del único nodo.

`/health` mide el proceso, no Mongo. API usa startup hasta 60s, readiness
5s/timeout5s/3 fallos y liveness 10s/timeout10s/6 fallos; no se debe reiniciar
el proceso por una caída de DB. Readiness TCP de Mongo sustituyó un `mongosh`
por probe que agotaba 3s bajo presión. Metrics-server conserva su manifiesto oficial
0.9.1 y añade la excepción TLS exclusiva de Kind y probes con timeout5s.
RollingUpdate: unavailable0/surge1, minReady5s, preStop5s, drenado Uvicorn25s,
terminación40s. PDB minAvailable1.

### Continuidad, persistencia, HPA y rollout

| Ensayo | Resultado observado | Evidencia |
|---|---|---|
| Eliminar UN pod API con 16 clientes | 15 500 requests, 0 errores; sustitución y tres eventos conservados; p95 163,66ms | [resiliencia](../evidencias/juan_ake_2026-12-13/resiliencia/) |
| Primer rollout | 8 926 requests, 16 HTTP503; NO cumple. Mongo dejó de estar Ready por timeout del exec probe; DNS headless sin endpoint | [intento fallido](../evidencias/juan_ake_2026-12-13/rollout_intento_1/) |
| Rollout corregido, dos contenidos de imagen distintos | 6 327 requests, 0 errores; datos conservados; p95 550,49ms. Cumple continuidad, no demuestra SLO de latencia | [rollout](../evidencias/juan_ake_2026-12-13/rollout/) |
| HPA con 150s de lecturas/16 clientes | 14 768 requests, 0 errores; escaló 2→4→3→2 sin forzar la bajada. p95 509,16ms | [HPA y extensión](../evidencias/juan_ake_2026-12-13/hpa/) |
| Integración normal con los simuladores de Kevin | 32/32 pasos; tres pods emisores → Auditorías por HTTP | [normal](../evidencias/juan_ake_2026-12-13/normal-simuladores.json) |

La ventana inicial de HPA fue insuficiente: metrics-server había reiniciado
por su timeout1s bajo contención. La extensión observa el MISMO HPA bajar de forma
natural tras recuperar métricas. El script actual permite hasta 600s y termina antes
solo si ya observó subida y vuelta a 2. No se oculta la ventana inicial fallida.
La comparación de imágenes no consiste en reetiquetar una imagen idéntica.
El rollout coincidió parcialmente con un escaneo, por lo que su p95 no es una
comparación causal de rendimiento con el ensayo anterior.

### Dataset, carga y límites del entorno

Dataset inicial de referencia: **20 814** eventos versión2: usuarios7016,
productos6805, préstamos6993. [Conteos](../evidencias/juan_ake_2026-12-13/dataset.json).
Es exclusivo de este clúster; nunca se vació una base histórica. La carga posterior
agrega registros y no debe compararse como si el número de documentos fuese fijo.

Se usa el script k6 2.4.0 de Emiliano sin cambiarlo: mezcla 20 % por cada emisor
y 40 % lectores; lecturas filtradas60 %, individuales30 %, paginadas10 %.
Base: 40 RPS, calentamiento1min, rampa2min y sostenida10min. La corrida acepta
expresamente SLO propuesto para exploración, sin modificar el archivo de acuerdo.
El generador tiene request500m/256Mi, límite memoria1Gi y comparte nodo con el objetivo.

La primera semilla con 20 VUs produjo timeouts y se interrumpió conservando resultados;
un segundo intento falló en preflight. Se recuperó SOLO el nodo de pruebas sin borrar
PVC; finalmente la semilla con 2 VUs añadió 11 000 eventos y permitió el dataset de referencia.
Los incidentes de preparación se conservan, no se presentan como capacidad medida.

Durante la base se observó fuerte presión CPU del nodo y timeouts/readiness fallida:
una muestra registró PSI CPU `some avg10=88.85`, memoria `1.65`, I/O `3.90`.
El host estaba usando aproximadamente 4,3Gi de swap. Esto demuestra contención del
entorno completo; no prueba que Mongo fuese el primer componente saturado.
El generador también consumía ~1 CPU y hay que considerar sus iteraciones descartadas.

Resultado base: 33 825 peticiones HTTP incluyendo reintentos, 15 288 iteraciones,
p95 sostenida de negocio **5 346,00ms**, errores de transporte **72,995 %**,
5xx **0 %**, 5 474 eventos confirmados201 y 3 713 eventos sin confirmar.
Terminó con exit99 por umbrales incumplidos. El 0 % de 5xx no acredita disponibilidad
cuando las conexiones fallan. Ventana sostenida aproximada 00:16:19–00:26:19Z;
el resumen terminó 00:26:41Z tras drenar peticiones.
[Resumen y crudo](../evidencias/juan_ake_2026-12-13/k6/juan-ake-base/).

Estrés 50→400RPS, escalones de 10s rampa+30s sostenida: abortó en preflight
porque `/health` no respondió (exit108), sin ejecutar los escalones.
[Intento conservado](../evidencias/juan_ake_2026-12-13/k6/juan-ake-estres/).
Por tanto **no se determinó un punto de ruptura fiable por escalones**: 40RPS
no fue sostenible en este entorno, pero falta una curva válida a tasas inferiores
y un generador con recursos independientes. No se atribuye una capacidad numérica a
la API ni se afirma cumplimiento global de los SLO. Los reinicios/readiness fallida
bajo sobrecarga están en las muestras; el servicio volvió a Ready al retirar la carga.
Captura real tomada durante la base:

![Grafana durante la carga](../evidencias/juan_ake_2026-12-13/dashboard-carga.jpg)

El rango de la captura incluye incidentes previos: sus máximos de 30 minutos NO
corresponden exclusivamente a la ventana sostenida. Comparar con los timestamps
crudos y las muestras de recursos, no con una cifra aislada de la captura.

### Antes/después de CPU

Primer experimento controlado, mismo dataset/16 clientes/45s, CPU500m→1000m:
8 887 requests, 9 errores, p95 170,69ms antes; 6 618 requests, 0 errores,
p95 323,24ms después. **No hubo mejora demostrada de latencia/throughput**;
se revirtió a 500m. [Datos sin ocultar](../evidencias/juan_ake_2026-12-13/cpu/).
No se añadió ningún índice ajeno ni se atribuye esta prueba a una mejora de Eliam.
El extra de cuello de botella exige una comparación que realmente demuestre mejora;
este ensayo por sí solo NO lo consigue.

### Reproducción y pendientes externos

Seguir [despliegue](despliegue.md), usando un kubeconfig privado y contexto explícito.
Todos los scripts y manifiestos necesarios están versionados. Tokens y contraseñas
se generan fuera de Git; los tokens de demostración caducan y deben regenerarse.
No usar datos de prueba como proveedor de autenticación real.

Pendientes externos: acuerdo humano de SLOs, reproducción en las otras cuatro máquinas,
JWT emitido por Usuarios real, publicación/CI del SHA integrado y aprobación del profesor
sobre la equivalencia del extra de dependencia caída. Mongo NO es un módulo HTTP ajeno.
La evidencia local de un humo no equivale a un nuevo Actions exitoso.

### Cierre solicitado por Juan Ake

Se detuvo el trabajo para subir la rama por solicitud expresa del usuario.
La comparación adicional `cpu-presupuesto/` quedó INTERRUMPIDA y no demuestra mejora;
se restauró el límite de API500m y el HPA. No usar sus resultados parciales como comparación completa.
**PENDIENTES de ejecución:** humo Kind efímero con la nueva base, escenario de caída
de Auditorías desde los simuladores y recuperación, caída controlada de Mongo con alerta
Grafana y correlación Loki exportada. Los scripts están preparados, pero no se presentan
como pruebas ejecutadas. No se determinó un punto de ruptura válido por escalones.

Verificaciones realizadas antes del cierre: suite con Mongo temporal 197 passed,
2 skipped (render sin kubectl), cobertura95,50 %; comprobación separada de los
5 tests de despliegue con kubectl, incluidos ambos renders, 5 passed. Ruff correcto
en la ejecución previa; sintaxis de los scripts/Python y git diff --check correctos.
Escaneo Trivy0.77.0 ARM64: cero CRITICAL con corrección disponible (ignore-unfixed);
no equivale a escanear AMD64 ni todos los niveles de severidad.

Al cerrar se detuvo `audits-juan-ake-control-plane` para liberar memoria, sin borrar
PVC ni clúster. Para retomarlo: `docker start audits-juan-ake-control-plane`,
exportar su kubeconfig con `crear_kind.sh` y esperar readiness. Los servicios
anteriores se volvieron a iniciar; no se modificó su configuración ni sus datos.

**Actualización del 13/14-dic (Emiliano):** se ejecutaron los pendientes listados arriba en
`kind-audits-emiliano`: Kind desde cero con la nueva base, caída de Auditorías desde los simuladores y su
recuperación (`evidencias/emiliano_2026-12-13/integracion/`), caída controlada de Mongo con la
alerta de Grafana, y correlación en Loki (`traza_request_id/`). El punto de ruptura válido por
escalones es 300 → 350 rps; ver la sección de medición formal al inicio de este documento.
