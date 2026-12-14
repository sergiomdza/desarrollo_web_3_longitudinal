# =============================================================================
# Equipo 6 - Notificaciones: levanta el módulo CON SUS DEPENDENCIAS en Kind.
#
#   MongoDB + Usuarios (Equipo 5) + Notificaciones + metrics-server (HPA)
#   + Prometheus/Grafana/Loki/Alloy + dashboard y alerta de Grafana.
#
# Uso (PowerShell, desde la raíz del repo o desde cualquier carpeta):
#   powershell -ExecutionPolicy Bypass -File backend\notifications\k8s\levantar_notificaciones.ps1
#   ... -Construir       # construye la imagen de Notificaciones con el código local en vez de jalarla de GHCR
#   ... -SinPortForward  # no abre los port-forward al final
#
# Requiere en el PATH: docker (Docker Desktop corriendo), kind, kubectl y git.
# Deja la salida completa en backend\notifications\k8s\ultima_ejecucion.log
# =============================================================================
param(
    [string]$Cluster = 'web3',
    [switch]$Construir,
    [switch]$SinPortForward,
    [string]$Timeout = '300s'
)

$ErrorActionPreference = 'Continue'
$NS = 'proyecto-final'
$K8sDir = $PSScriptRoot
$Modulo = (Resolve-Path "$PSScriptRoot\..").Path
$Repo = (Resolve-Path "$PSScriptRoot\..\..\..").Path
$Compartido = Join-Path $Repo 'kubernetes'
$GrafanaUser = 'grafana_admin'
$GrafanaPass = 'web3'
$Fallos = New-Object System.Collections.ArrayList

Start-Transcript -Path (Join-Path $K8sDir 'ultima_ejecucion.log') -Force | Out-Null

function Paso($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Aviso($msg) { Write-Host "!! $msg" -ForegroundColor Yellow }
# Parche JSON de kubectl vía archivo (evita problemas de comillas entre versiones de PowerShell).
function Parchar($ns, $recurso, $json) {
    $tmp = New-TemporaryFile
    [IO.File]::WriteAllText($tmp, $json)
    kubectl -n $ns patch $recurso --type=json --patch-file $tmp
    Remove-Item $tmp
}

function Esperar($recurso, $ns = $NS) {
    kubectl -n $ns rollout status $recurso "--timeout=$Timeout"
    if ($LASTEXITCODE -ne 0) { [void]$Fallos.Add($recurso); Aviso "$recurso no quedó listo" }
}

# Jala la imagen; si no se puede (privada, sin red), la construye localmente.
function Asegurar-Imagen($imagen, $contexto, $dockerfile, [bool]$forzar = $false) {
    if (-not $forzar) {
        docker pull $imagen 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { Write-Host "  Imagen jalada de GHCR: $imagen"; return $true }
        Aviso "No se pudo jalar $imagen; se construye con el código local."
    }
    docker build -t $imagen -f $dockerfile $contexto | Out-Host
    if ($LASTEXITCODE -ne 0) { [void]$Fallos.Add("build $imagen"); return $false }
    return $false
}

# --- 0. Herramientas ---------------------------------------------------------
Paso 'Verificando herramientas'
foreach ($cmd in 'docker', 'kind', 'kubectl', 'git') {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { Write-Host "Falta '$cmd' en el PATH"; Stop-Transcript; exit 1 }
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host 'Docker no está corriendo. Abre Docker Desktop y reintenta.'; Stop-Transcript; exit 1 }

# --- 1. Cluster y namespace --------------------------------------------------
Paso "Cluster Kind '$Cluster'"
if (@(kind get clusters 2>$null) -notcontains $Cluster) {
    kind create cluster --name $Cluster --config (Join-Path $Compartido 'products\kind-config.yaml')
    if ($LASTEXITCODE -ne 0) { Write-Host 'No se pudo crear el cluster.'; Stop-Transcript; exit 1 }
} else { Write-Host 'Ya existe, se reutiliza.' }
kubectl config use-context "kind-$Cluster" | Out-Null
kubectl get namespace $NS *> $null
if ($LASTEXITCODE -ne 0) { kubectl create namespace $NS }

# --- 2. metrics-server (lo necesita el HPA) -----------------------------------
Paso 'metrics-server (con --kubelet-insecure-tls para Kind)'
kubectl -n kube-system get deployment metrics-server *> $null
if ($LASTEXITCODE -ne 0) {
    kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
}
$argsMs = kubectl -n kube-system get deployment metrics-server -o jsonpath='{.spec.template.spec.containers[0].args}'
if ($argsMs -notmatch 'kubelet-insecure-tls') {
    Parchar 'kube-system' 'deployment/metrics-server' '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
}
Esperar 'deployment/metrics-server' 'kube-system'

# --- 3. MongoDB y stack de observabilidad (compartidos) -----------------------
Paso 'MongoDB + Prometheus + Grafana + Loki + Alloy'
kubectl apply -f (Join-Path $Compartido 'mongo_statefulset.yaml')
kubectl apply -f (Join-Path $Compartido 'monitoring_tools.yaml')
kubectl apply -f (Join-Path $Compartido 'logging.yaml')
# Reinicio para que tomen ConfigMaps nuevos si cambiaron.
kubectl -n $NS rollout restart deployment prometheus alloy | Out-Null
Esperar 'statefulset/mongo'
foreach ($d in 'prometheus', 'grafana', 'loki', 'alloy') { Esperar "deployment/$d" }

# --- 4. Dependencia: Usuarios & Autenticación (Equipo 5) ----------------------
Paso 'Dependencia: Usuarios (manifiesto de kubernetes/users del Equipo 5)'
$usersYaml = Join-Path $Compartido 'users\backend_deployment.yaml'
$usersImg = ((Select-String -Path $usersYaml -Pattern 'image:\s*(\S+)').Matches[0].Groups[1].Value)
$usersJalada = Asegurar-Imagen $usersImg (Join-Path $Repo 'backend\users') (Join-Path $Repo 'backend\users\dockerfile')
kind load docker-image $usersImg --name $Cluster
kubectl apply -f $usersYaml
if (-not $usersJalada) {
    # Imagen construida localmente: que el kubelet no intente jalarla de GHCR.
    Parchar $NS 'deployment/backend' '[{"op":"replace","path":"/spec/template/spec/containers/0/imagePullPolicy","value":"IfNotPresent"}]'
}
Esperar 'deployment/backend'

# --- 5. Notificaciones ---------------------------------------------------------
Paso 'Notificaciones (Equipo 6)'
$depYaml = Join-Path $K8sDir 'deployment.yaml'
$imagen = ((Select-String -Path $depYaml -Pattern 'image:\s*(\S+)').Matches[0].Groups[1].Value)
if ($imagen -like '*SHA_PENDIENTE') {
    $sha = (git -C $Repo rev-parse HEAD).Trim()
    $imagen = $imagen -replace 'SHA_PENDIENTE', $sha
    $Construir = $true
}
Write-Host "  Imagen: $imagen"
[void](Asegurar-Imagen $imagen $Modulo (Join-Path $Modulo 'Dockerfile') ([bool]$Construir))
kind load docker-image $imagen --name $Cluster

foreach ($f in 'configmap.yaml', 'secret.yaml', 'service.yaml', 'deployment.yaml', 'hpa.yaml', 'pdb.yaml') {
    kubectl apply -f (Join-Path $K8sDir $f)
}
# Si se construyó con otra etiqueta (código local), el Deployment la usa.
kubectl -n $NS set image deployment/notificaciones "notificaciones=$imagen" | Out-Null
Esperar 'deployment/notificaciones'

# --- 6. Grafana: dashboard + alerta del SLO -----------------------------------
Paso 'Grafana: dashboard y alerta'
$pf = Start-Process kubectl -ArgumentList "-n $NS port-forward svc/grafana-service 13000:3000" -WindowStyle Hidden -PassThru
$auth = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("${GrafanaUser}:${GrafanaPass}")) }
$g = 'http://localhost:13000'
try {
    $ok = $false
    for ($i = 0; $i -lt 60 -and -not $ok; $i++) {
        try { Invoke-RestMethod "$g/api/health" -TimeoutSec 3 | Out-Null; $ok = $true } catch { Start-Sleep 2 }
    }
    if (-not $ok) { throw 'Grafana no respondió' }

    $dash = [IO.File]::ReadAllText((Join-Path $K8sDir 'grafana\notificaciones-dashboard.json'))
    $body = '{"dashboard":' + $dash + ',"overwrite":true}'
    $r = Invoke-RestMethod -Method Post "$g/api/dashboards/db" -Headers $auth -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
    Write-Host "  Dashboard: $($r.status) -> $($r.url)"

    try { Invoke-RestMethod -Method Post "$g/api/folders" -Headers $auth -ContentType 'application/json' -Body '{"uid":"equipo6-alertas","title":"Notificaciones - alertas"}' | Out-Null } catch {}
    $prom = Invoke-RestMethod "$g/api/datasources/name/Prometheus" -Headers $auth
    $regla = [IO.File]::ReadAllText((Join-Path $K8sDir 'grafana\alerta-slo-5xx.json')).Replace('__PROM_UID__', $prom.uid)
    $bytes = [Text.Encoding]::UTF8.GetBytes($regla)
    try {
        Invoke-RestMethod -Method Put "$g/api/v1/provisioning/alert-rules/notificaciones-slo-5xx" -Headers ($auth + @{ 'X-Disable-Provenance' = 'true' }) -ContentType 'application/json; charset=utf-8' -Body $bytes | Out-Null
    } catch {
        Invoke-RestMethod -Method Post "$g/api/v1/provisioning/alert-rules" -Headers ($auth + @{ 'X-Disable-Provenance' = 'true' }) -ContentType 'application/json; charset=utf-8' -Body $bytes | Out-Null
    }
    Write-Host '  Alerta "Notificaciones - SLO errores 5xx > 1 %" creada.'
} catch {
    $det = if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }
    Aviso "Grafana: $det"; [void]$Fallos.Add('grafana')
} finally {
    Stop-Process -Id $pf.Id -ErrorAction SilentlyContinue
}

# --- 7. Resumen y port-forwards -----------------------------------------------
Paso 'Estado'
kubectl -n $NS get pods -o wide
kubectl -n $NS get hpa

if (-not $SinPortForward) {
    Paso 'Abriendo port-forwards en segundo plano'
    Get-CimInstance Win32_Process -Filter "Name='kubectl.exe'" | Where-Object { $_.CommandLine -match 'port-forward|proxy --port=8011' } | ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
    foreach ($a in "-n $NS port-forward svc/notificaciones 8005:80",
                   "-n $NS port-forward svc/users-service 8001:8000",
                   "-n $NS port-forward svc/prometheus-service 9090:9090",
                   "-n $NS port-forward svc/grafana-service 3000:3000",
                   "proxy --port=8011") {
        Start-Process kubectl -ArgumentList $a -WindowStyle Hidden | Out-Null
    }
    Write-Host @"
  Notificaciones  http://localhost:8005/docs
  Usuarios        http://localhost:8001/docs
  Prometheus      http://localhost:9090/targets
  Grafana         http://localhost:3000/d/notificaciones   ($GrafanaUser / $GrafanaPass)
  API de K8s      http://localhost:8011   (kubectl proxy, solo local)
"@
}

if ($Fallos.Count -gt 0) { Aviso ("Terminó con problemas en: " + ($Fallos -join ', ')) }
else { Write-Host "`nTodo listo." -ForegroundColor Green }
Stop-Transcript | Out-Null
