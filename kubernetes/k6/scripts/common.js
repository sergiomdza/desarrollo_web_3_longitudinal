// Código compartido por smoke.js y load.js: el "usuario virtual" (VU) de K6
// ejecuta este flujo CRUD contra el servicio de usuarios.
import http from 'k6/http';
import { check, group, sleep } from 'k6';
import { Rate } from 'k6/metrics';

// Dentro del cluster se usa el DNS del Service; se puede cambiar con la variable BASE_URL.
export const BASE_URL =
  __ENV.BASE_URL || 'http://users-service.proyecto-final.svc.cluster.local:8000';

const JSON_HEADERS = { 'Content-Type': 'application/json' };
export const errors5xx = new Rate('errors_5xx');

export function registrarRespuesta(res) {
  errors5xx.add(res.status >= 500);
  return res;
}

// Se etiqueta cada request con un "name" fijo. Sin esto, K6 crearía una serie
// distinta por cada /usuarios/<id> y las métricas por endpoint serían inútiles.
function params(name) {
  return { headers: JSON_HEADERS, tags: { name } };
}

function cuerpoNuevo() {
  return JSON.stringify({
    nombre: `K6 ${__VU}`,
    apellido: 'Prueba',
    email: `k6-${__VU}-${__ITER}-${Date.now()}@example.com`,
    password: 'K6-prueba-2026!',
    role: 'Usuario',
  });
}

// Una iteración completa: health -> crear -> login -> validar -> listar -> leer -> editar -> borrar.
// `pausa` simula el tiempo que tarda una persona entre acciones (think time).
export function flujoCrud(pausa = 1) {
  group('health', () => {
    const res = registrarRespuesta(
      http.get(`${BASE_URL}/usuarios/health`, params('GET /usuarios/health')),
    );
    check(res, { 'health 200': (r) => r.status === 200 });
  });

  const nuevoUsuario = cuerpoNuevo();
  const credenciales = JSON.parse(nuevoUsuario);
  let id;
  group('crear', () => {
    const res = registrarRespuesta(
      http.post(
        `${BASE_URL}/usuarios/create`,
        nuevoUsuario,
        params('POST /usuarios/create'),
      ),
    );
    const ok = check(res, { 'crear 201': (r) => r.status === 201 });
    if (ok) {
      try { id = res.json('id'); } catch (_) { id = null; }
      check(id, { 'crear devuelve id': (value) => Boolean(value) });
    }
  });

  // Si no se pudo crear no tiene sentido seguir con el resto de la iteración.
  if (!id) return;

  group('autenticacion', () => {
    const login = registrarRespuesta(
      http.post(
        `${BASE_URL}/auth/token`,
        { username: credenciales.email, password: credenciales.password },
        { tags: { name: 'POST /auth/token' } },
      ),
    );
    const autenticado = check(login, {
      'login 202': (r) => r.status === 202,
      'login entrega cookie': (r) => Boolean(r.cookies.access_token && r.cookies.access_token.length),
    });
    if (autenticado) {
      const validacion = registrarRespuesta(
        http.get(`${BASE_URL}/auth/validate`, params('GET /auth/validate')),
      );
      check(validacion, {
        'validar sesion 200': (r) => r.status === 200,
        'sesion corresponde al usuario': (r) => {
          try { return r.json('id') === id; } catch (_) { return false; }
        },
      });
    }
  });

  group('consultar', () => {
    const lista = registrarRespuesta(
      http.get(
        `${BASE_URL}/usuarios/`,
        params('GET /usuarios/'),
      ),
    );
    check(lista, { 'listar 200': (r) => r.status === 200 });

    const una = registrarRespuesta(
      http.get(
        `${BASE_URL}/usuarios/${id}`,
        params('GET /usuarios/{id}'),
      ),
    );
    check(una, { 'leer 200': (r) => r.status === 200 });
  });

  sleep(pausa);

  group('modificar y limpiar', () => {
    const put = registrarRespuesta(
      http.put(
        `${BASE_URL}/usuarios/update/${id}`,
        JSON.stringify({
          nombre: `K6 editado ${__VU}`,
          activo: true,
        }),
        params('PUT /usuarios/update/{id}'),
      ),
    );
    check(put, { 'editar 200': (r) => r.status === 200 });

    const del = registrarRespuesta(
      http.del(
        `${BASE_URL}/usuarios/delete/${id}`,
        null,
        params('DELETE /usuarios/delete/{id}'),
      ),
    );
    check(del, { 'borrar 200': (r) => r.status === 200 });
  });
}
