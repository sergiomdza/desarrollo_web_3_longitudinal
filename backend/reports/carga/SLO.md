# Objetivos de rendimiento (SLOs)

Definidos **antes** de correr la primera prueba. Se miden con 50 usuarios virtuales (VUs)
durante 5 minutos de carga sostenida, con la mezcla 70 % lecturas / 30 % escrituras de `carga.js`.

| # | SLO | Valor | Por qué ese valor |
| - | --- | ----- | ----------------- |
| 1 | Latencia p95 de toda la API | **< 500 ms** | Alimenta pantallas que se consultan de forma interactiva: por debajo de medio segundo se siente inmediato. Deja margen porque una estadística hace hasta dos llamadas a otros módulos, y cada uno valida el token con Usuarios. |
| 2 | Respuestas 5xx | **< 1 %** | Ninguno ocurre en operación normal; el 1 % absorbe un reinicio de pod o un tropiezo de una dependencia sin ocultar una falla real, que lo rebasa en segundos. |

**¿Por qué 50 VUs?** Reportes lo usa personal administrativo, no todos los alumnos. Cada VU
espera de 0.5 a 1.5 s entre acciones, así que 50 equivalen a unas 50 peticiones por segundo,
muy por encima de lo que genera una oficina completa consultando a la vez.

p95 = el 95 % de las peticiones terminó en ese tiempo o menos. Se usa en lugar del promedio
porque el promedio esconde a los usuarios que sí esperaron.
