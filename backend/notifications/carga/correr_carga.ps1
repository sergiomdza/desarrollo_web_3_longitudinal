# =============================================================================
# Equipo 6 - Corre la prueba de carga k6 DENTRO del cluster Kind (Job) y guarda
# la evidencia en carga\resultados\<modo>-<fecha>\:
#   k6.txt          salida completa de k6 (resumen y SLOs)
#   resumen.json    métricas de k6 en JSON
#   top_pods.txt    CPU y memoria de los pods cada 10 s (kubectl top)
#   hpa.txt         réplicas y CPU del HPA cada 10 s
#   eventos.txt     acciones (Usuarios caído / recuperado) con hora
#   maquina.txt     especificaciones de la máquina donde se corrió
#
# Uso (PowerShell):
#   powershell -ExecutionPolicy Bypass -File backend\notifications\carga\correr_carga.ps1
#   ... -Modo estres                 # escalones 10..150 VUs para hallar el límite
#   ... -Modo caida -UsuariosCaido   # Usuarios a 0 réplicas durante 4 min a mitad de la prueba
#   ... -Vus 50                      # usuarios virtuales del modo carga
#   ... -Modo estres -Escalones '200,300,400'   # otros escalones de VUs (entre comillas)
#
# Requisito: haber corrido antes k8s\levantar_notificaciones.ps1.
# =============================================================================
param(
    [ValidateSet('carga', 'estres', 'caida')][string]$Modo = 'carga',
    [int]$Vus = 0,
    [string]$Escalones = '',
    [switch]$UsuariosCaido,
    [string]$Etiqueta = ''
)

$ErrorActionPreference = 'Continue'
$NS = 'proyecto-final'
$Dir = $PSScriptRoot
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$Nombre = if ($Etiqueta) { "$Modo-$Etiqueta-$Stamp" } else { "$Modo-$Stamp" }
$Out = Join-Path $Dir "resultados\$Nombre"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Job = "k6-notificaciones-$Modo"

function Paso($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Evento($msg) { $l = "$(Get-Date -Format 'HH:mm:ss')  $msg"; Write-Host $l -ForegroundColor Yellow; Add-Content (Join-Path $Out 'eventos.txt') $l }

# --- Especificaciones de la máquina -------------------------------------------
Paso 'Especificaciones de la máquina'
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$cs = Get-CimInstance Win32_ComputerSystem
$os = Get-CimInstance Win32_OperatingSystem
$dockerCpus = docker info --format '{{.NCPU}}'
$dockerMem = [math]::Round(([double](docker info --format '{{.MemTotal}}')) / 1GB, 1)
@"
Fecha:            $(Get-Date -Format 'yyyy-MM-dd HH:mm')
Equipo:           $($cs.Manufacturer) $($cs.Model)
CPU:              $($cpu.Name.Trim()) ($($cpu.NumberOfCores) núcleos / $($cpu.NumberOfLogicalProcessors) hilos)
RAM:              $([math]::Round($cs.TotalPhysicalMemory / 1GB, 1)) GB
Sistema:          $($os.Caption) $($os.Version)
Docker Desktop:   $dockerCpus CPUs y $dockerMem GB asignados a la VM de Docker
Kubernetes:       Kind (1 control-plane + 2 workers), $(kubectl version -o json 2>$null | ConvertFrom-Json | ForEach-Object { $_.serverVersion.gitVersion })
Prueba:           modo=$Modo vus=$Vus usuariosCaido=$UsuariosCaido
"@ | Tee-Object -FilePath (Join-Path $Out 'maquina.txt')

# --- ConfigMap con el script y Job de k6 ----------------------------------------
Paso "Lanzando k6 ($Modo) dentro del cluster"
kubectl -n $NS delete job $Job --ignore-not-found | Out-Null
kubectl -n $NS create configmap k6-notificaciones --from-file=carga.js=(Join-Path $Dir 'carga.js') --dry-run=client -o yaml | kubectl apply -f - | Out-Null

$envVus = if ($Vus -gt 0) { "            - { name: VUS, value: `"$Vus`" }`n" } else { '' }
if ($Escalones) { $envVus += "            - { name: ESCALONES, value: `"$Escalones`" }`n" }
$jobYaml = @"
apiVersion: batch/v1
kind: Job
metadata:
  name: $Job
  namespace: $NS
  labels: { app: k6-notificaciones }
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 3600
  template:
    metadata:
      labels: { app: k6-notificaciones }
    spec:
      restartPolicy: Never
      containers:
        - name: k6
          image: grafana/k6:1.8.3
          args: ["run", "--quiet", "/scripts/carga.js"]
          env:
            - { name: MODO, value: "$Modo" }
$envVus            - { name: BASE_URL, value: "http://notificaciones.proyecto-final.svc.cluster.local" }
            - { name: USERS_URL, value: "http://users-service.proyecto-final.svc.cluster.local:8000" }
          resources:
            requests: { cpu: 250m, memory: 128Mi }
            limits: { memory: 1Gi }
          volumeMounts:
            - { name: scripts, mountPath: /scripts }
      volumes:
        - name: scripts
          configMap: { name: k6-notificaciones }
"@
$jobYaml | kubectl apply -f -
$inicio = Get-Date
Evento "Inicio de la prueba ($Modo)"

# --- Muestreo de recursos mientras corre -------------------------------------
$topFile = Join-Path $Out 'top_pods.txt'
$hpaFile = Join-Path $Out 'hpa.txt'
$caidoHecho = $false; $recuperadoHecho = $false
while ($true) {
    $estado = kubectl -n $NS get job $Job -o jsonpath='{.status.succeeded}{.status.failed}'
    $t = [int]((Get-Date) - $inicio).TotalSeconds
    $hora = Get-Date -Format 'HH:mm:ss'
    Add-Content $topFile "--- $hora (t=${t}s)"
    kubectl -n $NS top pods -l 'app in (notifications-backend,users-backend,mongo)' --no-headers 2>$null | Add-Content $topFile
    Add-Content $hpaFile "$hora t=${t}s  $(kubectl -n $NS get hpa notificaciones --no-headers 2>$null)"

    if ($UsuariosCaido -and -not $caidoHecho -and $t -ge 90) {
        kubectl -n $NS scale deployment backend --replicas=0 | Out-Null
        Evento 'Usuarios escalado a 0 réplicas (dependencia caída)'
        $caidoHecho = $true
    }
    if ($UsuariosCaido -and $caidoHecho -and -not $recuperadoHecho -and $t -ge 330) {
        kubectl -n $NS scale deployment backend --replicas=2 | Out-Null
        Evento 'Usuarios escalado de vuelta a 2 réplicas (recuperación)'
        $recuperadoHecho = $true
    }
    if ($estado) { break }
    Start-Sleep 10
}
Evento 'Fin de la prueba'

# --- Resultados ------------------------------------------------------------------
$log = kubectl -n $NS logs "job/$Job" 2>&1 | Out-String
$ini = $log.IndexOf('===RESUMEN_JSON_INICIO===')
$fin = $log.IndexOf('===RESUMEN_JSON_FIN===')
if ($ini -ge 0 -and $fin -gt $ini) {
    $log.Substring(0, $ini) | Set-Content -Encoding UTF8 (Join-Path $Out 'k6.txt')
    $log.Substring($ini + 25, $fin - $ini - 25).Trim() | Set-Content -Encoding UTF8 (Join-Path $Out 'resumen.json')
} else {
    $log | Set-Content -Encoding UTF8 (Join-Path $Out 'k6.txt')
}
Get-Content (Join-Path $Out 'k6.txt') | Select-Object -Last 60
kubectl -n $NS get hpa notificaciones | Add-Content $hpaFile
Write-Host "`nEvidencia guardada en: $Out" -ForegroundColor Green
Write-Host 'Toma captura del dashboard de Grafana (últimos 15 min) para el reporte.'
