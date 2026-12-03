#!/usr/bin/env bash
#
# Crea la colección "auditorias" en MongoDB con validación de esquema.
# Acepta eventos nuevos y conserva los documentos históricos del CRUD anterior.
#
# Sin pymongo: usa mongosh.
#   - Modo por defecto: ejecuta mongosh DENTRO del pod con kubectl exec
#     (no necesitas port-forward ni instalar nada; solo kubectl).
#   - Modo --local: usa un mongosh instalado en tu máquina contra localhost
#     (requiere abrir antes el túnel:
#      kubectl port-forward -n proyecto-final svc/mongo-service 27017:27017).
#
# Uso:
#   ./crear_auditorias.sh            # vía kubectl exec
#   ./crear_auditorias.sh --local    # vía mongosh local + port-forward

set -euo pipefail

# ---------------------------------------------------------------------------
# Variables de conexión (se pueden sobreescribir desde el entorno)
# ---------------------------------------------------------------------------
NAMESPACE="${NAMESPACE:-proyecto-final}"
POD="${POD:-}"                        # si está vacío, se detecta el primer pod "mongo"
MONGO_HOST="${MONGO_HOST:-localhost}"
MONGO_PORT="${MONGO_PORT:-27017}"
MONGO_USER="${MONGO_USER:-admin}"
MONGO_PASSWORD="${MONGO_PASSWORD:-web3}"
MONGO_AUTH_SOURCE="${MONGO_AUTH_SOURCE:-admin}"
MONGO_DB="${MONGO_DB:-DB_Proyecto}"
MONGO_COLLECTION="${MONGO_COLLECTION:-auditorias}"
MONGO_TIMEOUT_MS="${MONGO_TIMEOUT_MS:-5000}"

MODE="pod"
if [[ "${1:-}" == "--local" ]]; then
  MODE="local"
fi

# ---------------------------------------------------------------------------
# Lógica en JavaScript (se envía a mongosh por stdin)
# ---------------------------------------------------------------------------
js_script() {
cat <<EOF
const NOMBRE_DB = "${MONGO_DB}";
const NOMBRE_COL = "${MONGO_COLLECTION}";

const VALIDATOR = {
  \$jsonSchema: {
    bsonType: "object",
    anyOf: [
      // Los registros anteriores permanecen intactos; no se convierten en eventos.
      { required: ["id", "nombre", "usuario", "fecha"], properties: {
          id: { bsonType: "int" }, nombre: { bsonType: "string" },
          usuario: { bsonType: "string" }, fecha: { bsonType: "date" }
      } },
      { required: ["id", "id_evento", "modulo", "accion", "recurso_id", "usuario", "fecha", "registrada_en", "detalles"],
        properties: {
          id: { bsonType: "string" }, id_evento: { bsonType: "string" },
          modulo: { enum: ["productos", "prestamos"] },
          accion: { enum: ["crear", "modificar", "eliminar", "solicitar", "aprobar", "devolver"] },
          recurso_id: { bsonType: "string" }, usuario: { bsonType: "string" },
          fecha: { bsonType: "date" }, registrada_en: { bsonType: "date" },
          detalles: { bsonType: "object", minProperties: 1 }
        }
      }
    ]
  }
};

db.adminCommand({ ping: 1 });
print("Conectado a MongoDB");

const bd = db.getSiblingDB(NOMBRE_DB);

if (bd.getCollectionNames().includes(NOMBRE_COL)) {
  // Ya existe: actualiza el validador para mantenerlo al día
  assert.commandWorked(bd.runCommand({ collMod: NOMBRE_COL, validator: VALIDATOR }));
  print("La colección '" + NOMBRE_COL + "' ya existía; validador actualizado.");
} else {
  assert.commandWorked(bd.createCollection(NOMBRE_COL, { validator: VALIDATOR }));
  print("Colección '" + NOMBRE_COL + "' creada.");
}

const col = bd.getCollection(NOMBRE_COL);
col.createIndex({ id: 1 },       { unique: true, name: "idx_id_unico" });
col.createIndex({ usuario: 1 },  { name: "idx_usuario" });
col.createIndex({ fecha: -1 },   { name: "idx_fecha" });
print("Índices creados: id (único), usuario, fecha.");

// No se insertan, reemplazan ni eliminan auditorías al preparar el esquema.
print("Esquema preparado; los documentos históricos se conservan.");

print("Colecciones en '" + NOMBRE_DB + "': " + JSON.stringify(bd.getCollectionNames()));
EOF
}

# ---------------------------------------------------------------------------
# Ejecución
# ---------------------------------------------------------------------------
MONGOSH_ARGS=(
  --quiet --norc
  --username "$MONGO_USER"
  --password "$MONGO_PASSWORD"
  --authenticationDatabase "$MONGO_AUTH_SOURCE"
)

if [[ "$MODE" == "local" ]]; then
  command -v mongosh >/dev/null 2>&1 || {
    echo "ERROR: mongosh no está instalado. Usa el modo por defecto (kubectl exec)." >&2
    exit 1
  }
  echo "Modo local: conectando a ${MONGO_HOST}:${MONGO_PORT}"
  js_script | mongosh "mongodb://${MONGO_HOST}:${MONGO_PORT}/?serverSelectionTimeoutMS=${MONGO_TIMEOUT_MS}" \
    "${MONGOSH_ARGS[@]}" \
    || { echo "ERROR de MongoDB: revisa el port-forward y las credenciales." >&2; exit 1; }
else
  command -v kubectl >/dev/null 2>&1 || {
    echo "ERROR: kubectl no está instalado." >&2
    exit 1
  }
  if [[ -z "$POD" ]]; then
    POD="$(kubectl get pods -n "$NAMESPACE" -o name | grep -m1 -i mongo | sed 's|^pod/||' || true)"
  fi
  [[ -n "$POD" ]] || {
    echo "ERROR: no se encontró un pod de mongo en el namespace '$NAMESPACE' (define POD=...)." >&2
    exit 1
  }
  echo "Modo pod: ejecutando mongosh en ${NAMESPACE}/${POD}"
  js_script | kubectl exec -i -n "$NAMESPACE" "$POD" -- mongosh "${MONGOSH_ARGS[@]}" \
    || { echo "ERROR de MongoDB: revisa el pod y las credenciales." >&2; exit 1; }
fi