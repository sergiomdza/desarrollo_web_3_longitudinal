# Kubernetes y rendimiento — Juan Ake

Ejecución local del 13–14 de diciembre de 2026 (UTC; Mérida UTC−6).
Base: `equipo_1_ord_juan`, commit `808ac6b1155517c6a22e06796feb5035f81854c5`.
Evidencias: [carpeta completa](../evidencias/juan_ake_2026-12-13/).
No se modificó la lógica de los otros integrantes ni el stack compartido.

## Alcance y condiciones

Estas mediciones son **exploratorias**. `carga/slo/slos-v1.json` permanece en estado
`propuesto`; falta aprobación de Emiliano/Juan Felipe antes de una corrida formal.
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

## Configuración conservada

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

## Continuidad, persistencia, HPA y rollout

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

## Dataset, carga y límites del entorno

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

## Antes/después de CPU

Primer experimento controlado, mismo dataset/16 clientes/45s, CPU500m→1000m:
8 887 requests, 9 errores, p95 170,69ms antes; 6 618 requests, 0 errores,
p95 323,24ms después. **No hubo mejora demostrada de latencia/throughput**;
se revirtió a 500m. [Datos sin ocultar](../evidencias/juan_ake_2026-12-13/cpu/).
No se añadió ningún índice ajeno ni se atribuye esta prueba a una mejora de Eliam.
El extra de cuello de botella exige una comparación que realmente demuestre mejora;
este ensayo por sí solo NO lo consigue.

## Reproducción y pendientes externos

Seguir [despliegue](despliegue.md), usando un kubeconfig privado y contexto explícito.
Todos los scripts y manifiestos necesarios están versionados. Tokens y contraseñas
se generan fuera de Git; los tokens de demostración caducan y deben regenerarse.
No usar datos de prueba como proveedor de autenticación real.

Pendientes externos: acuerdo humano de SLOs, reproducción en las otras cuatro máquinas,
JWT emitido por Usuarios real, publicación/CI del SHA integrado y aprobación del profesor
sobre la equivalencia del extra de dependencia caída. Mongo NO es un módulo HTTP ajeno.
La evidencia local de un humo no equivale a un nuevo Actions exitoso.

## Cierre solicitado por Juan Ake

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
