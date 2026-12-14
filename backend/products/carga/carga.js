// Prueba de carga del módulo Categorías & Ubicaciones (Equipo 2) con k6.
//
// Uso rápido (con los port-forward que abre correr_carga.sh):
//   k6 run -e MODO=humo  carga/carga.js   # 1 VU, 30 s: ¿funciona todo?
//   k6 run -e MODO=carga carga/carga.js   # la prueba oficial con los SLOs (~8.5 min)
//   k6 run -e MODO=estres carga/carga.js  # sube de 20 a 120 VUs para ver dónde se rompe
//   k6 run -e MODO=auditoria_caida carga/carga.js   # lo usa auditoria_caida.sh
//
// Variables (-e NOMBRE=valor):
//   BASE_URL     API de Categorías & Ubicaciones   (default http://localhost:8000)
//   USERS_URL    API de Usuarios, para el login    (default http://localhost:8001)
//   K6_EMAIL / K6_PASSWORD   usuario de la prueba (se crea como Admin si no existe)
//   VUS          usuarios virtuales en la carga sostenida (default 20)
//   SEMILLA      activos que se crean en setup() para leer y prestar (default 40)
//
// Qué hace cada usuario virtual (VU): elige una acción al azar con los pesos de
// ACCIONES (70% lecturas, 30% escrituras), la ejecuta, revisa la respuesta y
// "piensa" entre 0.5 y 1.5 s, como lo haría una persona.
import http from 'k6/http';
import exec from 'k6/execution';
import { check, fail, sleep } from 'k6';
import { Counter, Rate } from 'k6/metrics';

const MODO = __ENV.MODO || 'carga';
const BASE_URL = (__ENV.BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
const USERS_URL = (__ENV.USERS_URL || 'http://localhost:8001').replace(/\/$/, '');
const EMAIL = __ENV.K6_EMAIL || 'k6.carga@equipo2.test';
const PASSWORD = __ENV.K6_PASSWORD || 'CargaK6-Equipo2';
const VUS = parseInt(__ENV.VUS || '20', 10);
const SEMILLA = parseInt(__ENV.SEMILLA || '40', 10);

// ----------------------------------------------------------------------------
// SLOs (thresholds). Si alguno no se cumple, k6 termina con código 99.
//   - Lecturas  p95 < 500 ms:  token con Usuarios + consulta a Mongo.
//   - Escrituras p95 < 1000 ms: lo anterior + el registro en Auditoría.
//   - 5xx < 1% y checks > 99%.
// ----------------------------------------------------------------------------
const SLO_LECTURA_MS = 500;
const SLO_ESCRITURA_MS = 1000;

const SLOS = {
  'http_req_duration{tipo:lectura}': [`p(95)<${SLO_LECTURA_MS}`],
  'http_req_duration{tipo:escritura}': [`p(95)<${SLO_ESCRITURA_MS}`],
  errores_5xx: ['rate<0.01'],
  checks: ['rate>0.99'],
};

// Etapas del modo estrés: cada una dura 2 min con más VUs. Cada request lleva la
// etiqueta "etapa" y hay un threshold por etapa, así el resumen de k6 dice en
// qué número de VUs se dejó de cumplir cada SLO.
const ETAPAS_ESTRES = [20, 40, 60, 80, 100, 120];
const DURACION_ETAPA_S = 120;
const RAMPA_ETAPA_S = 15;

function opcionesPorModo() {
  if (MODO === 'humo') {
    return { vus: 1, duration: '30s', thresholds: SLOS };
  }
  if (MODO === 'carga') {
    return {
      stages: [
        { duration: '1m', target: 5 }, // calentamiento: conexiones, caché de Mongo
        { duration: '2m', target: VUS }, // rampa
        { duration: '5m', target: VUS }, // carga sostenida: aquí se miden los SLOs
        { duration: '30s', target: 0 }, // bajada
      ],
      thresholds: SLOS,
    };
  }
  if (MODO === 'estres') {
    const stages = [];
    for (const vus of ETAPAS_ESTRES) {
      stages.push({ duration: `${RAMPA_ETAPA_S}s`, target: vus });
      stages.push({ duration: `${DURACION_ETAPA_S - RAMPA_ETAPA_S}s`, target: vus });
    }
    stages.push({ duration: '30s', target: 0 });
    const thresholds = { checks: ['rate>0.99'] };
    for (const vus of ETAPAS_ESTRES) {
      thresholds[`http_req_duration{tipo:lectura,etapa:${vus}}`] = [`p(95)<${SLO_LECTURA_MS}`];
      thresholds[`http_req_duration{tipo:escritura,etapa:${vus}}`] = [`p(95)<${SLO_ESCRITURA_MS}`];
      thresholds[`errores_5xx{etapa:${vus}}`] = ['rate<0.01'];
    }
    return { stages, thresholds };
  }
  if (MODO === 'auditoria_caida') {
    // auditoria_caida.sh baja Auditoría a 0 réplicas en el minuto 2 y la sube en
    // el 4. Las lecturas no dependen de Auditoría: deben seguir dentro del SLO.
    // Las escrituras pueden fallar, pero solo con un error controlado
    // (502/503/504 con "dependencia": "auditoria"), nunca con un 500.
    return {
      vus: 10,
      duration: '6m',
      thresholds: {
        'http_req_duration{tipo:lectura}': [`p(95)<${SLO_LECTURA_MS}`],
        errores_no_controlados: ['rate<0.01'],
        'checks{controlado:si}': ['rate>0.99'],
      },
    };
  }
  throw new Error(`MODO desconocido: ${MODO} (usa humo, carga, estres o auditoria_caida)`);
}

export const options = {
  ...opcionesPorModo(),
  // setup() hace login y siembra activos; con un cluster lento puede tardar.
  setupTimeout: '2m',
  teardownTimeout: '2m',
  // Para que el resumen muestre también p(99) además de p(90) y p(95).
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

// 5xx de lecturas y escrituras (no cuenta setup ni teardown)
const errores5xx = new Rate('errores_5xx');
// En auditoria_caida: respuestas que NO son un error controlado
const erroresNoControlados = new Rate('errores_no_controlados');
// Cuántas veces cambiar_estado encontró el activo ya en ese estado (409 esperado)
const conflictosEstado = new Counter('conflictos_estado');
// Escrituras rechazadas porque Auditoría no estaba (solo en auditoria_caida)
const escriturasSinAuditoria = new Counter('escrituras_sin_auditoria');

// ----------------------------------------------------------------------------
// Datos variados
// ----------------------------------------------------------------------------
const CATEGORIAS = [
  { nombre: 'Tecnología', descripcion: 'Equipo de cómputo' },
  { nombre: 'Mobiliario', descripcion: 'Sillas, mesas y estantes' },
  { nombre: 'Laboratorio', descripcion: 'Material de prácticas' },
  { nombre: 'Audiovisual', descripcion: 'Proyectores y bocinas' },
  { nombre: 'Herramientas', descripcion: 'Taller de mantenimiento' },
];
const UBICACIONES = [
  { nombre: 'Almacén', sede: 'Mérida', piso: 0 },
  { nombre: 'Biblioteca', sede: 'Mérida', piso: 1 },
  { nombre: 'Laboratorio de cómputo', sede: 'Mérida', piso: 2 },
  { nombre: 'Sala de juntas', sede: 'Valladolid', piso: 1 },
  { nombre: 'Taller', sede: 'Valladolid', piso: 0 },
];
const NOMBRES = ['Laptop', 'Proyector', 'Silla', 'Microscopio', 'Taladro', 'Monitor', 'Tablet', 'Bocina'];
const MARCAS = ['Lenovo', 'Epson', 'HP', 'Dell', 'Bosch', 'Samsung', 'Apple', 'Steren'];

// En setup() y teardown() no existe __ITER (no hay iteración): se usa "setup".
function iteracion() {
  return typeof __ITER === 'undefined' ? 'setup' : __ITER;
}

function azar(lista) {
  return lista[Math.floor(Math.random() * lista.length)];
}

function nuevoActivo(prefijo) {
  const nombre = azar(NOMBRES);
  return {
    // Código único por corrida, VU e iteración: teardown() borra por este prefijo
    codigo: `${prefijo}-${__VU}-${iteracion()}-${Math.floor(Math.random() * 1e6)}`,
    nombre: `${nombre} ${azar(MARCAS)}`,
    categoria: azar(CATEGORIAS),
    ubicacion: azar(UBICACIONES),
    valor_adquisicion: Math.round((300 + Math.random() * 40000) * 100) / 100,
    descripcion: `Creado por k6 (${MODO})`,
  };
}

// ----------------------------------------------------------------------------
// HTTP
// ----------------------------------------------------------------------------
let contadorRequests = 0;

function etapaActual() {
  // __VU es 0 en setup() y teardown(): ahí no hay escenario ni etapa
  if (MODO !== 'estres' || __VU === 0) return null;
  const segundos = (Date.now() - exec.scenario.startTime) / 1000;
  const indice = Math.min(Math.floor(segundos / DURACION_ETAPA_S), ETAPAS_ESTRES.length - 1);
  return String(ETAPAS_ESTRES[indice]);
}

// name: ruta "plantilla" para que /activos/<id> no cree una serie por id.
function params(token, name, tipo, extra = {}) {
  contadorRequests += 1;
  const tags = { name, tipo };
  const etapa = etapaActual();
  if (etapa) tags.etapa = etapa;
  return {
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
      // Se puede buscar en Loki: {app="categorias-ubicaciones"} |= "k6-..."
      'X-Request-Id': `k6-${__VU}-${iteracion()}-${contadorRequests}`,
    },
    tags,
    ...extra,
  };
}

function registrarResultado(res) {
  // Las métricas propias no heredan las etiquetas del request: se pasa la etapa
  // para que el threshold errores_5xx{etapa:N} del modo estrés funcione.
  const etapa = etapaActual();
  const tags = etapa ? { etapa } : {};
  errores5xx.add(res.status >= 500, tags);
  if (MODO !== 'auditoria_caida') return;
  const controlado = esErrorControladoDeAuditoria(res);
  erroresNoControlados.add(res.status >= 500 && !controlado);
  if (controlado) escriturasSinAuditoria.add(1);
}

function esErrorControladoDeAuditoria(res) {
  if (![502, 503, 504].includes(res.status)) return false;
  try {
    return res.json('dependencia') === 'auditoria';
  } catch (_) {
    return false;
  }
}

// Una escritura es correcta si salió bien o, en auditoria_caida, si falló de
// forma controlada porque Auditoría no estaba.
function escrituraOk(res, esperado) {
  if (esperado.includes(res.status)) return true;
  return MODO === 'auditoria_caida' && esErrorControladoDeAuditoria(res);
}

function checkEscritura(res, nombre, esperado) {
  const tags = MODO === 'auditoria_caida' ? { controlado: 'si' } : {};
  return check(res, { [nombre]: (r) => escrituraOk(r, esperado) }, tags);
}

function checkLectura(res, nombre, condicion) {
  const tags = MODO === 'auditoria_caida' ? { controlado: 'si' } : {};
  return check(res, { [nombre]: condicion }, tags);
}

// ----------------------------------------------------------------------------
// setup(): login, verificación de permisos y semilla de activos
// ----------------------------------------------------------------------------
function tokenDeCookie(res) {
  const cookies = res.cookies && res.cookies.access_token;
  if (!cookies || cookies.length === 0) return null;
  // Usuarios la manda como "Bearer <token>", a veces entre comillas
  const valor = decodeURIComponent(cookies[0].value).replace(/^"|"$/g, '').trim();
  return valor.toLowerCase().startsWith('bearer ') ? valor.slice(7).trim() : valor;
}

function login() {
  // 1) Crear el usuario de la prueba como Admin (409 = ya existía)
  const alta = http.post(
    `${USERS_URL}/usuarios/create`,
    JSON.stringify({ nombre: 'K6', apellido: 'Carga', email: EMAIL, role: 'Admin', password: PASSWORD }),
    { headers: { 'Content-Type': 'application/json' }, tags: { name: 'setup', tipo: 'setup' } },
  );
  if (![201, 409].includes(alta.status)) {
    fail(`No se pudo crear el usuario ${EMAIL} en Usuarios (${USERS_URL}): HTTP ${alta.status} ${alta.body}`);
  }

  // 2) Login: formulario username/password; el token llega en la cookie access_token
  const res = http.post(
    `${USERS_URL}/auth/token`,
    { username: EMAIL, password: PASSWORD },
    { tags: { name: 'setup', tipo: 'setup' } },
  );
  const token = tokenDeCookie(res);
  if (res.status >= 300 || !token) {
    fail(`Login falló en ${USERS_URL}/auth/token: HTTP ${res.status} ${res.body}`);
  }
  return token;
}

export function setup() {
  const token = login();

  // 3) Verificar que el token sirve y que el rol puede escribir
  const prueba = http.get(`${BASE_URL}/activos?codigo=__k6_ping__`, params(token, 'setup', 'setup'));
  if (prueba.status !== 200) {
    fail(`GET ${BASE_URL}/activos respondió ${prueba.status}: ${prueba.body}. ¿Está el port-forward?`);
  }

  // 4) Semilla: activos para leer y prestar durante la prueba
  const prefijo = `K6-${Date.now().toString(36).toUpperCase()}`;
  const ids = [];
  for (let i = 0; i < SEMILLA; i += 1) {
    const res = http.post(`${BASE_URL}/activos`, JSON.stringify(nuevoActivo(prefijo)), params(token, 'setup', 'setup'));
    if (res.status !== 201) {
      fail(`No se pudo sembrar el activo ${i + 1}/${SEMILLA}: HTTP ${res.status} ${res.body}`);
    }
    ids.push(res.json('id'));
  }
  console.log(`setup: login como ${EMAIL}, ${ids.length} activos sembrados con prefijo ${prefijo}`);
  return { token, ids, prefijo };
}

// ----------------------------------------------------------------------------
// Acciones (pesos suman 100: 70 lecturas + 30 escrituras)
// ----------------------------------------------------------------------------
const creadosPorEsteVU = []; // ids que este VU creó y puede modificar/eliminar

function filtroAlAzar() {
  const opciones = [
    () => 'estado=libre',
    () => 'estado=prestado',
    () => `categoria=${encodeURIComponent(azar(CATEGORIAS).nombre.slice(0, 5).toLowerCase())}`,
    () => `ubicacion=${encodeURIComponent(azar(UBICACIONES).nombre.split(' ')[0])}`,
    () => `nombre=${encodeURIComponent(azar(NOMBRES).toLowerCase())}`,
    () => 'codigo=K6-',
    () => `categoria=${encodeURIComponent(azar(CATEGORIAS).nombre)}&estado=libre`,
  ];
  return azar(opciones)();
}

function listarSinFiltro(data) {
  const res = http.get(`${BASE_URL}/activos`, params(data.token, 'GET /activos', 'lectura'));
  registrarResultado(res);
  checkLectura(res, 'listar 200', (r) => r.status === 200);
}

function listarConFiltro(data) {
  const res = http.get(`${BASE_URL}/activos?${filtroAlAzar()}`, params(data.token, 'GET /activos?filtros', 'lectura'));
  registrarResultado(res);
  checkLectura(res, 'listar con filtro 200', (r) => r.status === 200 && Array.isArray(r.json()));
}

function verUno(data) {
  const id = azar(data.ids);
  const res = http.get(`${BASE_URL}/activos/${id}`, params(data.token, 'GET /activos/{id}', 'lectura'));
  registrarResultado(res);
  checkLectura(res, 'ver uno 200', (r) => r.status === 200 && r.json('id') === id);
}

function crear(data) {
  const res = http.post(
    `${BASE_URL}/activos`,
    JSON.stringify(nuevoActivo(data.prefijo)),
    params(data.token, 'POST /activos', 'escritura'),
  );
  registrarResultado(res);
  checkEscritura(res, 'crear 201', [201]);
  if (res.status === 201) creadosPorEsteVU.push(res.json('id'));
}

function modificar(data) {
  if (creadosPorEsteVU.length === 0) return crear(data);
  const id = azar(creadosPorEsteVU);
  const cuerpo = nuevoActivo(data.prefijo);
  cuerpo.descripcion = `Modificado por k6 en la iteración ${iteracion()}`;
  const res = http.put(`${BASE_URL}/activos/${id}`, JSON.stringify(cuerpo), params(data.token, 'PUT /activos/{id}', 'escritura'));
  registrarResultado(res);
  checkEscritura(res, 'modificar 200', [200]);
}

function cambiarEstado(data) {
  // Varios VUs prestan y devuelven los mismos activos de la semilla, como harían
  // varios préstamos a la vez: un 409 es una respuesta correcta, no un error.
  const id = azar(data.ids);
  const estado = Math.random() < 0.5 ? 'prestado' : 'libre';
  const res = http.patch(
    `${BASE_URL}/activos/${id}/estado`,
    JSON.stringify({ estado }),
    params(data.token, 'PATCH /activos/{id}/estado', 'escritura', {
      responseCallback: http.expectedStatuses(200, 409),
    }),
  );
  registrarResultado(res);
  checkEscritura(res, 'cambiar estado 200/409', [200, 409]);
  if (res.status === 409) conflictosEstado.add(1);
}

function eliminar(data) {
  if (creadosPorEsteVU.length === 0) return crear(data);
  const id = creadosPorEsteVU.pop();
  const res = http.del(`${BASE_URL}/activos/${id}`, null, params(data.token, 'DELETE /activos/{id}', 'escritura'));
  registrarResultado(res);
  const ok = checkEscritura(res, 'eliminar 204', [204]);
  if (!ok || res.status !== 204) creadosPorEsteVU.push(id); // no se borró: se intenta después
}

export const ACCIONES = [
  { peso: 15, fn: listarSinFiltro }, //  lecturas: 70
  { peso: 25, fn: listarConFiltro },
  { peso: 30, fn: verUno },
  { peso: 8, fn: crear }, //             escrituras: 30
  { peso: 8, fn: modificar },
  { peso: 8, fn: cambiarEstado },
  { peso: 6, fn: eliminar },
];

function elegirAccion() {
  let r = Math.random() * 100;
  for (const accion of ACCIONES) {
    r -= accion.peso;
    if (r < 0) return accion.fn;
  }
  return ACCIONES[ACCIONES.length - 1].fn;
}

export default function (data) {
  elegirAccion()(data);
  sleep(0.5 + Math.random()); // tiempo de "pensar" de una persona: 0.5 a 1.5 s
}

// ----------------------------------------------------------------------------
// teardown(): borra todo lo que creó esta corrida (semilla y lo de los VUs)
// ----------------------------------------------------------------------------
export function teardown(data) {
  const res = http.get(`${BASE_URL}/activos?codigo=${encodeURIComponent(data.prefijo)}`, params(data.token, 'teardown', 'setup'));
  if (res.status !== 200) {
    console.warn(`teardown: no se pudo listar lo creado (HTTP ${res.status}); bórralo con codigo=${data.prefijo}`);
    return;
  }
  let borrados = 0;
  for (const activo of res.json()) {
    const del = http.del(`${BASE_URL}/activos/${activo.id}`, null, params(data.token, 'teardown', 'setup'));
    if (del.status === 204) borrados += 1;
  }
  console.log(`teardown: ${borrados} activos de prueba borrados (prefijo ${data.prefijo})`);
}
