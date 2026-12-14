// =============================================================================
// Prueba de carga del módulo de Notificaciones (Equipo 6) con k6.
//
// Escenario realista: 70 % lecturas / 30 % escrituras sobre varios endpoints,
// con datos variados (tipos, canales, destinatarios y filtros distintos).
// Cada escritura de una notificación llama a Usuarios (dependencia real).
//
// Modos (variable MODO):
//   carga   (default) calentamiento -> rampa -> carga sostenida -> bajada.
//           Verifica los SLOs con VUS usuarios virtuales (default 30).
//   estres  escalones de 10, 25, 50, 75, 100 y 150 VUs (1 min c/u) para
//           encontrar con qué carga se deja de cumplir el SLO de latencia
//           (otros escalones con ESCALONES=200,300,400).
//   caida   carga constante de VUS (default 20) durante DURACION (default 8m);
//           se usa mientras Usuarios se escala a 0 (correr_carga.ps1 -UsuariosCaido).
//
// SLOs (definidos ANTES de correr; ver carga/REPORTE.md):
//   SLO 1: p95 de latencia < 300 ms
//   SLO 2: tasa de errores 5xx < 1 %
// =============================================================================
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Counter } from 'k6/metrics';
import { textSummary } from 'https://jslib.k6.io/k6-summary/0.1.0/index.js';

const BASE = __ENV.BASE_URL || 'http://notificaciones.proyecto-final.svc.cluster.local';
const USERS = __ENV.USERS_URL || 'http://users-service.proyecto-final.svc.cluster.local:8000';
const MODO = __ENV.MODO || 'carga';
const VUS = parseInt(__ENV.VUS || (MODO === 'caida' ? '20' : '30'), 10);
// Escalones del modo estrés (VUs por minuto). Se pueden cambiar con ESCALONES=200,300,400.
const ESCALONES = (__ENV.ESCALONES || '10,25,50,75,100,150').split(',').map((v) => parseInt(v, 10));
const etiqueta = (vus) => `${String(vus).padStart(3, '0')}vus`;

// SLO 2 se mide con una métrica propia: solo cuenta 5xx (un 404 o 422
// provocado a propósito no es un error del servicio).
const errores5xx = new Rate('errores_5xx');
const respuestas = new Counter('respuestas_por_codigo');

const SLOS = {
  http_req_duration: ['p(95)<300'],
  errores_5xx: ['rate<0.01'],
};

function escenarios() {
  if (MODO === 'estres') {
    const s = {};
    ESCALONES.forEach((vus, i) => {
      s[`e${vus}`] = {
        executor: 'constant-vus',
        vus,
        duration: '1m',
        startTime: `${i}m`,
        tags: { etapa: etiqueta(vus) },
        gracefulStop: '5s',
      };
    });
    return s;
  }
  if (MODO === 'caida') {
    return {
      caida: { executor: 'constant-vus', vus: VUS, duration: __ENV.DURACION || '8m' },
    };
  }
  return {
    carga: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: 5 }, // calentamiento
        { duration: '1m', target: VUS }, // rampa
        { duration: '3m', target: VUS }, // carga sostenida
        { duration: '30s', target: 0 }, // bajada
      ],
      gracefulRampDown: '10s',
    },
  };
}

function umbrales() {
  if (MODO !== 'estres') return SLOS;
  // Un sub-umbral por escalón: así el resumen trae el p95 de cada etapa.
  const t = { ...SLOS };
  ESCALONES.forEach((vus) => {
    const etapa = etiqueta(vus);
    t[`http_req_duration{etapa:${etapa}}`] = ['p(95)<300'];
    t[`errores_5xx{etapa:${etapa}}`] = ['rate<0.01'];
  });
  return t;
}

export const options = {
  scenarios: escenarios(),
  thresholds: umbrales(),
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  // Si una etapa no cumple, la prueba sigue: se quiere ver hasta dónde llega.
  noConnectionReuse: false,
};

const TIPOS = ['recordatorio_devolucion', 'alerta_vencimiento', 'confirmacion_aprobacion',
  'confirmacion_rechazo', 'notificacion_general'];
const CANALES = ['email', 'whatsapp', 'push', 'in_app'];
const ESTADOS = ['pendiente', 'enviada', 'leida'];
const EVENTOS = ['prestamo_aprobado', 'prestamo_rechazado', 'prestamo_por_vencer',
  'prestamo_vencido', 'prestamo_devuelto'];

const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const JSON_H = { 'Content-Type': 'application/json' };

function params(nombre) {
  // X-Request-Id único por request: permite rastrear cualquier petición de la
  // prueba en Loki a través de Notificaciones y Usuarios.
  return {
    headers: { ...JSON_H, 'X-Request-Id': `k6-${MODO}-${__VU}-${__ITER}-${Date.now()}` },
    tags: { name: nombre },
  };
}

function registrar(res) {
  errores5xx.add(res.status >= 500 || res.status === 0);
  respuestas.add(1, { status: String(res.status) });
}

// --- setup: crea destinatarios reales en Usuarios y notificaciones base -----
export function setup() {
  const sello = Date.now();
  const usuarios = [];
  for (let i = 0; i < 20; i++) {
    const res = http.post(`${USERS}/usuarios/create`, JSON.stringify({
      nombre: `Carga${i}`,
      apellido: 'K6',
      email: `carga.${sello}.${i}@unimodelo.edu.mx`,
      password: 'Password123!',
      role: 'Usuario',
    }), { headers: JSON_H });
    if (res.status === 201) usuarios.push(res.json('id'));
  }
  if (usuarios.length === 0) {
    throw new Error(`No se pudieron crear usuarios en ${USERS} (¿Usuarios está arriba?)`);
  }

  const ids = [];
  for (let i = 0; i < 40; i++) {
    const res = http.post(`${BASE}/notificaciones`, JSON.stringify({
      codigo: `BASE-${sello}-${i}`,
      tipo: pick(TIPOS),
      canal: pick(CANALES),
      destinatario_id: pick(usuarios),
      titulo: 'Notificación base de la prueba',
      mensaje: 'Creada en el setup de k6',
    }), { headers: JSON_H });
    if (res.status === 201) ids.push(res.json('id'));
  }
  return { usuarios, ids, sello };
}

// --- Operaciones -----------------------------------------------------------
function listar(data) {
  const filtros = [
    `estado=${pick(ESTADOS)}`,
    `tipo=${pick(TIPOS)}`,
    `destinatario_id=${pick(data.usuarios)}`,
    `skip=${Math.floor(Math.random() * 40)}&limit=10`,
    'limit=20',
  ];
  const res = http.get(`${BASE}/notificaciones?${pick(filtros)}`, params('GET /notificaciones'));
  registrar(res);
  check(res, { 'listar 200': (r) => r.status === 200 });
}

function obtener(data) {
  // 5 % de las consultas piden un ID inexistente (404 esperado).
  const inexistente = Math.random() < 0.05;
  const id = inexistente ? '000000000000000000000000' : pick(data.ids);
  const res = http.get(`${BASE}/notificaciones/${id}`, params('GET /notificaciones/{id}'));
  registrar(res);
  check(res, { 'obtener 200/404': (r) => r.status === (inexistente ? 404 : 200) });
}

function crear(data) {
  const res = http.post(`${BASE}/notificaciones`, JSON.stringify({
    codigo: `K6-${data.sello}-${__VU}-${__ITER}-${Math.floor(Math.random() * 1e6)}`,
    tipo: pick(TIPOS),
    canal: pick(CANALES),
    destinatario_id: pick(data.usuarios),
    titulo: `Aviso ${pick(['de devolución', 'de vencimiento', 'general'])}`,
    mensaje: 'Mensaje generado por la prueba de carga',
  }), params('POST /notificaciones'));
  registrar(res);
  check(res, { 'crear 201': (r) => r.status === 201 });
  return res.status === 201 ? res.json('id') : null;
}

function actualizar(data) {
  const id = pick(data.ids);
  const res = Math.random() < 0.5
    ? http.patch(`${BASE}/notificaciones/${id}/leida`, null, params('PATCH /notificaciones/{id}/leida'))
    : http.put(`${BASE}/notificaciones/${id}`, JSON.stringify({ estado: pick(ESTADOS) }),
      params('PUT /notificaciones/{id}'));
  registrar(res);
  check(res, { 'actualizar 200': (r) => r.status === 200 });
}

function evento(data) {
  const res = http.post(`${BASE}/eventos/prestamos`, JSON.stringify({
    evento: pick(EVENTOS),
    prestamo_id: `P${data.sello % 100000}-${__VU}-${__ITER}`,
    usuario_id: pick(data.usuarios),
    activo_nombre: pick(['Laptop Dell', 'Proyector Epson', 'Cámara Sony', 'Tablet']),
    fecha_devolucion: new Date(Date.now() + 7 * 864e5).toISOString(),
  }), params('POST /eventos/prestamos'));
  registrar(res);
  check(res, { 'evento 200': (r) => r.status === 200 });
}

function borrar(id) {
  const res = http.del(`${BASE}/notificaciones/${id}`, null, params('DELETE /notificaciones/{id}'));
  registrar(res);
  check(res, { 'borrar 204': (r) => r.status === 204 });
}

// --- Iteración: 70 % lecturas / 30 % escrituras ------------------------------
export default function (data) {
  const r = Math.random();
  if (r < 0.40) listar(data);
  else if (r < 0.70) obtener(data);
  else if (r < 0.82) {
    const id = crear(data);
    // 1 de cada 3 notificaciones creadas se borra después (DELETE).
    if (id && Math.random() < 0.33) borrar(id);
  } else if (r < 0.92) actualizar(data);
  else evento(data);

  sleep(0.3 + Math.random() * 0.4); // tiempo de "pensar" entre acciones
}

// Resumen en JSON entre marcadores para que correr_carga.ps1 lo guarde.
export function handleSummary(data) {
  return {
    stdout: textSummary(data, { indent: ' ', enableColors: false })
      + '\n===RESUMEN_JSON_INICIO===\n' + JSON.stringify(data) + '\n===RESUMEN_JSON_FIN===\n',
  };
}
