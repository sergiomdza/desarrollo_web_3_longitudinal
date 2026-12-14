# Interfaces de despliegue de Juan Ake

Base leída: equipo_1_ord_juan, 808ac6b. No se cambian modelos, contrato, auth ni métricas.
La fuente de verdad es k8s/; ci/render.sh cambia únicamente su base por defecto.
El humo de Emiliano sigue usando su Mongo efímero y Secret propio. Los manifiestos antiguos exclusivos de Auditorías se retiran; las entradas shell redirigen al módulo.
El stack compartido permanece intacto. En el entorno aislado se despliega UNA instancia por componente usando sus archivos versionados.
/health mide salud del proceso (contrato de Eliam), no Mongo: su caída debe producir 503 sin provocar reinicios por liveness.
Los JWT de simuladores de Kevin se habilitan solo de forma explícita en el clúster aislado. No se simula el proveedor real de Usuarios.
Los SLO de Emiliano/Juan Felipe siguen propuestos: cualquier ejecución con ese JSON es exploratoria hasta su aprobación humana.
La imagen 6e6720beb8f7c146a8b81e13aee12ec8006b0d09 tiene Actions exitoso 49046310227. La candidata de Juanfe se etiqueta por su commit y se distingue de la publicada.
