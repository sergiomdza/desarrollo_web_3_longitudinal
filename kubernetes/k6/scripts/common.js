// Código compartido por smoke.js y load.js: el "usuario virtual" (VU) de K6
// ejecuta este flujo CRUD contra el servicio de notificaciones.
import http from 'k6/http';
import { check, group, sleep } from 'k6';
import { Rate } from 'k6/metrics';

// Dentro del cluster se usa el DNS del Service; se puede cambiar con la variable BASE_URL.
export const BASE_URL =
  __ENV.BASE_URL || 'http://notificaciones.proyecto-final.svc.cluster.local';

const JSON_HEADERS = { 'Content-Type': 'application/json' };
const TIPOS = [
  'notificacion_general',
  'alerta_vencimiento',
  'confirmacion_aprobacion',
];
const CANALES = ['email', 'whatsapp', 'push', 'in_app'];

export const errors5xx = new Rate('errors_5xx');

export function registrarRespuesta(res) {
  errors5xx.add(res.status >= 500);
  return res;
}

// Se etiqueta cada request con un "name" fijo. Sin esto, K6 crearía una serie
// distinta por cada /notificaciones/<id> y las métricas por endpoint serían inútiles.
function params(name) {
  return { headers: JSON_HEADERS, tags: { name } };
}

function cuerpoNuevo() {
  const tipo = TIPOS[(__VU + __ITER) % TIPOS.length];
  const canal = CANALES[(__VU + __ITER) % CANALES.length];

  return JSON.stringify({
    // El código debe ser único (Mongo tiene un índice único): VU + iteración + timestamp.
    codigo: `K6-${__VU}-${__ITER}-${Date.now()}`,
    tipo,
    canal,
    destinatario_id: `usuario-k6-${__VU}`,
    titulo: `K6 ${tipo} ${__VU}-${__ITER}`,
    mensaje: `Mensaje de prueba por ${canal}, usuario ${__VU}, iteración ${__ITER}`,
  });
}

// Una iteración completa: health -> crear -> listar -> leer -> editar -> borrar.
// `pausa` simula el tiempo que tarda una persona entre acciones (think time).
export function flujoCrud(pausa = 1) {
  group('health', () => {
    const res = registrarRespuesta(
      http.get(`${BASE_URL}/health`, params('GET /health')),
    );
    check(res, { 'health 200': (r) => r.status === 200 });
  });

  let id;
  group('crear', () => {
    const res = registrarRespuesta(
      http.post(
        `${BASE_URL}/notificaciones`,
        cuerpoNuevo(),
        params('POST /notificaciones'),
      ),
    );
    const ok = check(res, { 'crear 201': (r) => r.status === 201 });
    if (ok) id = res.json('id');
  });

  // Si no se pudo crear no tiene sentido seguir con el resto de la iteración.
  if (!id) return;

  group('consultar', () => {
    const lista = registrarRespuesta(
      http.get(
        `${BASE_URL}/notificaciones?limit=20&tipo=${TIPOS[(__VU + __ITER) % TIPOS.length]}`,
        params('GET /notificaciones'),
      ),
    );
    check(lista, { 'listar 200': (r) => r.status === 200 });

    const una = registrarRespuesta(
      http.get(
        `${BASE_URL}/notificaciones/${id}`,
        params('GET /notificaciones/{id}'),
      ),
    );
    check(una, { 'leer 200': (r) => r.status === 200 });
  });

  sleep(pausa);

  group('modificar y limpiar', () => {
    const put = registrarRespuesta(
      http.put(
        `${BASE_URL}/notificaciones/${id}`,
        JSON.stringify({
          titulo: `K6 editada ${__VU}-${__ITER}`,
          estado: 'enviada',
        }),
        params('PUT /notificaciones/{id}'),
      ),
    );
    check(put, { 'editar 200': (r) => r.status === 200 });

    const del = registrarRespuesta(
      http.del(
        `${BASE_URL}/notificaciones/${id}`,
        null,
        params('DELETE /notificaciones/{id}'),
      ),
    );
    check(del, { 'borrar 204': (r) => r.status === 204 });
  });
}
