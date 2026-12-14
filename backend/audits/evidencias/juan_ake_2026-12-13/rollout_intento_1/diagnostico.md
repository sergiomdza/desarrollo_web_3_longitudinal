# Primer rollout: fallo observado y corrección

Ventana 23:35:44–23:36:44 UTC, 13-dic-2026. 8926 solicitudes; 16 respuestas 503, cero errores de transporte. p95 311.89 ms. No cumple actualización sin errores.

Los errores de API de 23:36:24–25 fueron ServerSelectionTimeoutError con Name or service not known para audits-mongo.proyecto-final.svc.cluster.local. Kubernetes registró readiness de Mongo agotando 3 s desde 23:36:03 a 23:36:36. Con una sola réplica detrás de un Service headless, retirar su endpoint puede dejar el nombre sin direcciones.

Corrección en el manifiesto de Mongo: readiness TCP y startup TCP, sin iniciar un proceso mongosh en cada probe. La conexión autenticada y los índices se siguen verificando mediante app.schema al desplegar; TCP no se presenta como prueba de salud funcional. No se modificó MongoDB ni la API para esconder 503; se repite el mismo rollout y 16 clientes de lectura. Ver carpeta rollout para el resultado posterior.
