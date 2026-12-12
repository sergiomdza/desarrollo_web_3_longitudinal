// Carga de Auditorías con k6. Ver carga/README.md para perfiles, variables y lectura de resultados.
//
// Tipo de evidencia: CARGA DIRECTA k6 -> Auditorías que REPRESENTA a los tres
// emisores (un escenario por origen, con su credencial). No es la prueba de
// integración por emisores HTTP reales/simulados; esa evidencia es otra.

import http from 'k6/http';
import { sleep } from 'k6';
import exec from 'k6/execution';
import { Counter, Rate } from 'k6/metrics';
import { ACCIONES_POR_MODULO, CAMPOS_EVENTO, elegir, elegirPonderado, entero, nuevoEvento } from './lib/datos.js';

// ---------------------------------------------------------------- configuración
const ENV = __ENV;
const BASE_URL = (ENV.BASE_URL || '').replace(/\/+$/, '');
const PERFIL = ENV.PERFIL || 'humo';
const SLO_FILE = ENV.SLO_FILE || '../slo/slos-v1.json';
const SLO = JSON.parse(open(SLO_FILE));
const COND = SLO.condiciones;
const ORIGENES = Object.keys(ACCIONES_POR_MODULO);
const TIMEOUT = ENV.TIMEOUT_PETICION || '5s';
const MAX_REINTENTOS = Number(ENV.MAX_REINTENTOS || 3);
const RESULTADOS_DIR = (ENV.RESULTADOS_DIR || 'resultados/ultimo').replace(/\/+$/, '');

// Credenciales: archivo (CREDENCIALES_FILE) o JSON en variable (CREDENCIALES_JSON, p. ej. secreto de CI).
// Se cargan en init porque open() solo existe ahí; su validez se comprueba en setup().
let CRED = null;
if (ENV.CREDENCIALES_JSON) CRED = JSON.parse(ENV.CREDENCIALES_JSON);
else if (ENV.CREDENCIALES_FILE) CRED = JSON.parse(open(ENV.CREDENCIALES_FILE));

function segundos(texto) {
  const m = String(texto).match(/^(\d+h)?(\d+m)?(\d+s)?$/);
  if (!m || !texto) throw new Error(`Duración no válida: ${texto} (usar p. ej. 1m30s)`);
  return (parseInt(m[1] || '0', 10) * 3600) + (parseInt(m[2] || '0', 10) * 60) + parseInt(m[3] || '0', 10);
}

function parsearMezcla(texto) {
  if (!texto) return { ...COND.mezcla };
  const mezcla = {};
  for (const parte of texto.split(',')) {
    const [clave, valor] = parte.split('=');
    mezcla[clave.trim()] = Number(valor);
  }
  return mezcla;
}

const MEZCLA = parsearMezcla(ENV.MEZCLA);
const MEZCLA_LECTURA = ENV.MEZCLA_LECTURA ? parsearMezcla(ENV.MEZCLA_LECTURA) : { ...COND.mezcla_lectura };
const sumaMezcla = Object.values(MEZCLA).reduce((a, b) => a + b, 0);
if (Math.abs(sumaMezcla - 1) > 0.001) throw new Error(`MEZCLA debe sumar 1 (suma ${sumaMezcla})`);
if (PERFIL !== 'semilla' && ORIGENES.some((o) => !(MEZCLA[o] > 0))) {
  throw new Error('La mezcla debe incluir tráfico de los tres orígenes (usuarios, productos, prestamos)');
}

const TASA = Number(ENV.TASA || COND.tasa_objetivo_rps);
const CALENTAMIENTO = ENV.CALENTAMIENTO || COND.calentamiento;
const RAMPA = ENV.RAMPA || COND.rampa;
const SOSTENIDA = ENV.SOSTENIDA || COND.sostenida;
const VUS_MAX = Number(ENV.VUS_MAX || 300);

// Una corrida "formal" usa exactamente las condiciones de un SLO acordado.
const condicionesModificadas = ['TASA', 'CALENTAMIENTO', 'RAMPA', 'SOSTENIDA', 'MEZCLA', 'MEZCLA_LECTURA'].filter((v) => ENV[v] !== undefined);
const FORMAL = PERFIL === 'base' && SLO.estado === 'acordado' && condicionesModificadas.length === 0;
if (PERFIL === 'base' && SLO.estado !== 'acordado' && ENV.PERMITIR_SLO_PROPUESTO !== '1') {
  throw new Error(`El SLO ${SLO.version} está '${SLO.estado}'. Acordarlo antes de medir, o PERMITIR_SLO_PROPUESTO=1 para una corrida EXPLORATORIA.`);
}

// ---------------------------------------------------------------- métricas
const tasa5xx = new Rate('tasa_5xx');                          // 5xx / respuestas HTTP recibidas
const tasaTransporte = new Rate('tasa_errores_transporte');    // sin respuesta HTTP (timeout, conexión)
const erroresFixture = new Counter('errores_fixture');         // 401/403/422: datos o credenciales mal hechos
const erroresNegocio = new Counter('errores_negocio');         // 404 de ID existente, 409/200 en evento nuevo, filtro incoherente
const errores4xxOtros = new Counter('errores_4xx_otros');
const reintentos = new Counter('reintentos');
const eventosNuevos = new Counter('eventos_creados_201');
const reintentosDeduplicados = new Counter('reintentos_deduplicados_200');
const eventosPerdidos = new Counter('eventos_sin_confirmar');

http.setResponseCallback(http.expectedStatuses(200, 201));

// ---------------------------------------------------------------- escenarios
function porMinuto(tasaTotal, fraccion) {
  return Math.max(1, Math.round(tasaTotal * fraccion * 60));
}

function escenario(nombre, fraccion, etapas, extra = {}) {
  const lectura = nombre === 'lectura';
  return {
    executor: 'ramping-arrival-rate',
    exec: lectura ? 'leer' : 'escribir',
    tags: { origen: lectura ? 'lector' : nombre },
    startRate: 0,
    timeUnit: '1m',
    preAllocatedVUs: Math.max(2, Math.ceil(VUS_MAX * fraccion / 4)),
    maxVUs: Math.max(5, Math.ceil(VUS_MAX * fraccion)),
    stages: etapas.map((e) => ({ duration: e.duration, target: porMinuto(e.tasa, fraccion) })),
    ...extra,
  };
}

function escenariosMezcla(etapas) {
  const escenarios = {};
  for (const [nombre, fraccion] of Object.entries(MEZCLA)) {
    if (fraccion > 0) escenarios[nombre === 'lectura' ? 'lectores' : `emisor_${nombre}`] = escenario(nombre, fraccion, etapas);
  }
  return escenarios;
}

// Escalones del perfil de estrés: TASA_INICIAL, +PASO ... hasta TASA_MAXIMA.
const ESTRES = {
  inicial: Number(ENV.TASA_INICIAL || 10),
  paso: Number(ENV.PASO || 10),
  maxima: Number(ENV.TASA_MAXIMA || 200),
  rampa: segundos(ENV.RAMPA_ESCALON || '30s'),
  escalon: segundos(ENV.ESCALON || '2m'),
};
const ESCALONES = [];
for (let t = ESTRES.inicial; t <= ESTRES.maxima; t += ESTRES.paso) ESCALONES.push(t);

const UMBRAL_P95 = SLO.slos.find((s) => s.id === 'SLO-1').umbral;
const UMBRAL_5XX = SLO.slos.find((s) => s.id === 'SLO-2').umbral;

function configuracion() {
  const validez = {
    errores_fixture: [{ threshold: 'count==0', abortOnFail: true }],
    tasa_errores_transporte: ['rate<0.01'],
    errores_negocio: ['count==0'],
  };
  switch (PERFIL) {
    case 'humo':
      return {
        scenarios: escenariosMezcla([{ duration: '5s', tasa: 2 }, { duration: ENV.DURACION || '25s', tasa: 2 }]),
        thresholds: validez,
      };
    case 'base':
      return {
        scenarios: escenariosMezcla([
          { duration: CALENTAMIENTO, tasa: TASA * 0.2 },
          { duration: RAMPA, tasa: TASA },
          { duration: SOSTENIDA, tasa: TASA },
        ]),
        thresholds: {
          ...validez,
          'http_req_duration{fase:sostenida,clase:negocio}': [UMBRAL_P95],
          'tasa_5xx{fase:sostenida}': [UMBRAL_5XX],
          // Desglose informativo (sin umbral propio en el SLO).
          'http_req_duration{fase:sostenida,tipo:escritura}': ['max>=0'],
          'http_req_duration{fase:sostenida,tipo:lectura}': ['max>=0'],
        },
      };
    case 'estres': {
      const etapas = [];
      for (const t of ESCALONES) {
        etapas.push({ duration: `${ESTRES.rampa}s`, tasa: t }, { duration: `${ESTRES.escalon}s`, tasa: t });
      }
      const thresholds = {
        ...validez,
        // Corte de seguridad: el sistema ya colapsó, no tiene sentido seguir subiendo.
        tasa_5xx: [{ threshold: 'rate<0.5', abortOnFail: true, delayAbortEval: '30s' }],
        tasa_errores_transporte: [{ threshold: 'rate<0.5', abortOnFail: true, delayAbortEval: '30s' }],
      };
      for (const t of ESCALONES) {
        thresholds[`http_req_duration{escalon:${t},clase:negocio}`] = [UMBRAL_P95];
        thresholds[`tasa_5xx{escalon:${t}}`] = [UMBRAL_5XX];
      }
      return { scenarios: escenariosMezcla(etapas), thresholds };
    }
    case 'continuo': {
      // Tráfico estable para eliminar un pod, hacer rollout o tirar Mongo durante la prueba.
      const tasa = Number(ENV.TASA_CONTINUA || Math.max(5, Math.round(TASA / 2)));
      return {
        scenarios: escenariosMezcla([{ duration: '30s', tasa }, { duration: ENV.DURACION || '20m', tasa }]),
        thresholds: {
          errores_fixture: [{ threshold: 'count==0', abortOnFail: true }],
          'http_req_duration{clase:negocio}': [UMBRAL_P95],
          tasa_5xx: [UMBRAL_5XX],
          tasa_errores_transporte: ['rate<0.01'],
          eventos_sin_confirmar: ['count==0'],
        },
      };
    }
    case 'semilla':
      return {
        scenarios: {
          semilla: {
            executor: 'shared-iterations',
            exec: 'escribir',
            vus: Number(ENV.SEMILLA_VUS || 10),
            iterations: Number(ENV.SEMILLA_TOTAL || 1000),
            maxDuration: ENV.DURACION || '30m',
            tags: { origen: 'semilla' },
          },
        },
        thresholds: { errores_fixture: [{ threshold: 'count==0', abortOnFail: true }], eventos_sin_confirmar: ['count==0'] },
      };
    default:
      throw new Error(`PERFIL desconocido: ${PERFIL} (humo|base|estres|continuo|semilla)`);
  }
}

const conf = configuracion();
export const options = {
  scenarios: conf.scenarios,
  thresholds: conf.thresholds,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)', 'count'],
  setupTimeout: ENV.SETUP_TIMEOUT || '5m',
  tags: { perfil: PERFIL },
  discardResponseBodies: false,
};

// ---------------------------------------------------------------- utilidades
function fase() {
  if (PERFIL === 'base') {
    const t = (Date.now() - exec.scenario.startTime) / 1000;
    const c = segundos(CALENTAMIENTO);
    const r = segundos(RAMPA);
    if (t < c) return { fase: 'calentamiento' };
    if (t < c + r) return { fase: 'rampa' };
    return { fase: 'sostenida' };
  }
  if (PERFIL === 'estres') {
    const t = (Date.now() - exec.scenario.startTime) / 1000;
    const bloque = ESTRES.rampa + ESTRES.escalon;
    const i = Math.min(Math.floor(t / bloque), ESCALONES.length - 1);
    return t - (i * bloque) < ESTRES.rampa ? { fase: 'transicion', escalon: 'transicion' } : { fase: 'escalon', escalon: String(ESCALONES[i]) };
  }
  return { fase: PERFIL };
}

function cabeceras(token) {
  return { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` };
}

function clasificar(res, tags) {
  const recibida = res.status > 0;
  tasaTransporte.add(!recibida, tags);
  if (!recibida) return 'transporte';
  tasa5xx.add(res.status >= 500, tags);
  if (res.status >= 500) return 'http_5xx';
  if ([401, 403, 422].includes(res.status)) {
    erroresFixture.add(1, { ...tags, status: String(res.status) });
    return 'fixture';
  }
  if (res.status >= 400 && ![404, 409].includes(res.status)) errores4xxOtros.add(1, tags);
  return 'ok';
}

const REINTENTABLE = new Set([0, 502, 503, 504]);

// Envía con reintentos limitados y espera creciente. El cuerpo es el MISMO en
// cada intento: un reintento conserva id_evento y fecha.
function enviar(metodo, url, cuerpo, token, tags) {
  let res;
  for (let intento = 1; intento <= MAX_REINTENTOS + 1; intento += 1) {
    const t = { ...tags, ...fase(), clase: 'negocio', intento: String(intento) };
    res = http.request(metodo, url, cuerpo, { headers: cabeceras(token), tags: t, timeout: TIMEOUT });
    clasificar(res, t);
    if (!REINTENTABLE.has(res.status) || intento > MAX_REINTENTOS) return { res, intento };
    reintentos.add(1, t);
    sleep(Math.min(2, 0.2 * (2 ** (intento - 1))) + (Math.random() * 0.1));
  }
  return { res, intento: MAX_REINTENTOS + 1 };
}

// ---------------------------------------------------------------- setup
function verificarContrato() {
  const res = http.get(`${BASE_URL}/openapi.json`, { tags: { clase: 'setup' }, timeout: '10s' });
  if (res.status !== 200) exec.test.abort(`No se pudo leer /openapi.json (HTTP ${res.status})`);
  const api = res.json();
  const faltan = [];
  if (!api.paths['/auditorias'] || !api.paths['/auditorias'].post || !api.paths['/auditorias'].get) faltan.push('/auditorias POST/GET');
  if (!api.paths['/auditorias/{id}']) faltan.push('/auditorias/{id}');
  const esquemas = api.components.schemas;
  const entrada = esquemas.AuditoriaCreate || {};
  const requeridos = entrada.required || [];
  for (const c of requeridos) if (!CAMPOS_EVENTO.includes(c)) faltan.push(`campo requerido nuevo: ${c}`);
  for (const c of CAMPOS_EVENTO) if (!(entrada.properties || {})[c]) faltan.push(`campo inexistente: ${c}`);
  const modulos = (esquemas.Modulo || {}).enum || [];
  const acciones = (esquemas.Accion || {}).enum || [];
  for (const [m, lista] of Object.entries(ACCIONES_POR_MODULO)) {
    if (!modulos.includes(m)) faltan.push(`módulo ${m}`);
    for (const a of lista) if (!acciones.includes(a)) faltan.push(`acción ${a}`);
  }
  if (faltan.length) exec.test.abort(`El generador no coincide con el contrato publicado: ${faltan.join(', ')}`);
  return api.info ? api.info.version : 'desconocida';
}

export function setup() {
  if (!BASE_URL) exec.test.abort('Definir BASE_URL (p. ej. http://audits-service.proyecto-final.svc.cluster.local:8001)');
  const salud = http.get(`${BASE_URL}/health`, { tags: { clase: 'setup' }, timeout: '10s' });
  if (salud.status !== 200) exec.test.abort(`/health respondió ${salud.status}`);
  const versionContrato = verificarContrato();

  if (!CRED || !CRED.emisores || !CRED.lectores || !CRED.lectores.length) {
    exec.test.abort('Faltan credenciales (CREDENCIALES_FILE o CREDENCIALES_JSON; ver credenciales.example.json)');
  }
  for (const o of ORIGENES) {
    if (!(CRED.emisores[o] || []).length) exec.test.abort(`Faltan credenciales del emisor ${o}`);
  }

  // Preflight: si una credencial o un dato del fixture es rechazado, NO se mide.
  const ids = [];
  const porOrigen = Math.max(1, Math.ceil(Number(ENV.SEMILLAS_SETUP || 30) / ORIGENES.length));
  for (const o of ORIGENES) {
    for (const [i, cred] of CRED.emisores[o].entries()) {
      for (let n = 0; n < (i === 0 ? porOrigen : 1); n += 1) {
        const r = http.post(`${BASE_URL}/auditorias`, JSON.stringify(nuevoEvento(o, cred.actor_id)), { headers: cabeceras(cred.token), tags: { clase: 'setup' }, timeout: '10s' });
        if (r.status !== 201) exec.test.abort(`Preflight ${o}/${cred.actor_id}: HTTP ${r.status}. Corregir credencial/fixture; esta corrida no mide capacidad.`);
        ids.push(r.json('id'));
      }
    }
  }
  for (const lector of CRED.lectores) {
    const r = http.get(`${BASE_URL}/auditorias?limit=1`, { headers: cabeceras(lector.token), tags: { clase: 'setup' }, timeout: '10s' });
    if (r.status !== 200) exec.test.abort(`Preflight lector ${lector.actor_id}: HTTP ${r.status}`);
  }
  // Amplía el conjunto de IDs existentes con los ya guardados (semilla previa).
  const lector = CRED.lectores[0];
  let total = 0;
  for (let offset = 0; offset < Number(ENV.IDS_EXISTENTES || 500); offset += 100) {
    const r = http.get(`${BASE_URL}/auditorias?limit=100&offset=${offset}`, { headers: cabeceras(lector.token), tags: { clase: 'setup' }, timeout: '10s' });
    if (r.status !== 200) break;
    const pagina = r.json();
    total = pagina.total;
    for (const item of pagina.items) ids.push(item.id);
    if (pagina.items.length < 100) break;
  }
  const actores = Object.values(CRED.emisores).flat().map((c) => c.actor_id);
  return { ids: [...new Set(ids)], total, actores, versionContrato, inicio: new Date().toISOString() };
}

// ---------------------------------------------------------------- tráfico
export function escribir() {
  // El escenario emisor_<origen> fija el origen; la semilla reparte entre los tres.
  const nombre = exec.scenario.name;
  const origen = nombre.startsWith('emisor_') ? nombre.slice('emisor_'.length) : elegir(ORIGENES);
  const cred = elegir(CRED.emisores[origen]);
  const evento = nuevoEvento(origen, cred.actor_id);   // UUID/fecha nuevos: es otro evento de negocio
  const cuerpo = JSON.stringify(evento);
  const { res, intento } = enviar('POST', `${BASE_URL}/auditorias`, cuerpo, cred.token, { tipo: 'escritura', name: 'POST /auditorias' });
  if (res.status === 201) {
    eventosNuevos.add(1);
  } else if (res.status === 200 && intento > 1) {
    reintentosDeduplicados.add(1);      // el primer intento sí se guardó; el reintento lo confirmó
  } else if (res.status === 200 || res.status === 409) {
    erroresNegocio.add(1, { motivo: `evento_nuevo_${res.status}` });
  } else {
    eventosPerdidos.add(1, { status: String(res.status) });
  }
}

function coincide(item, filtros) {
  return Object.entries(filtros).every(([k, v]) => item[k] === v);
}

export function leer(data) {
  const lector = elegir(CRED.lectores);
  const tipo = elegirPonderado(MEZCLA_LECTURA);
  if (tipo === 'individual' && data.ids.length) {
    const id = elegir(data.ids);
    const { res } = enviar('GET', `${BASE_URL}/auditorias/${id}`, null, lector.token, { tipo: 'lectura', name: 'GET /auditorias/{id}' });
    if (res.status === 404) erroresNegocio.add(1, { motivo: 'id_existente_404' });
    return;
  }
  const filtros = {};
  let limit = 50;
  let offset = 0;
  if (tipo === 'lista_paginada') {
    offset = 50 * entero(0, Math.floor(Math.min(data.total, 2000) / 50));
  } else {
    const modulo = elegir(Object.keys(ACCIONES_POR_MODULO));
    if (Math.random() < 0.8) filtros.modulo = modulo;
    if (filtros.modulo && Math.random() < 0.5) filtros.accion = elegir(ACCIONES_POR_MODULO[modulo]);
    if (Math.random() < 0.4) filtros.actor_id = elegir(data.actores);
    limit = elegir([10, 20, 50]);
    offset = elegir([0, 0, 0, limit]);
  }
  const query = Object.entries({ ...filtros, limit, offset }).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
  const { res } = enviar('GET', `${BASE_URL}/auditorias?${query}`, null, lector.token, { tipo: 'lectura', name: tipo === 'lista_paginada' ? 'GET /auditorias (paginada)' : 'GET /auditorias (filtrada)' });
  if (res.status === 200) {
    const pagina = res.json();
    if (!Array.isArray(pagina.items) || pagina.items.length > limit || !pagina.items.every((it) => coincide(it, filtros))) {
      erroresNegocio.add(1, { motivo: 'lista_incoherente' });
    }
  }
}

// ---------------------------------------------------------------- resumen
function valor(data, metrica, campo) {
  const m = data.metrics[metrica];
  return m && m.values[campo] !== undefined ? m.values[campo] : null;
}

function umbrales(data) {
  const filas = [];
  for (const [metrica, m] of Object.entries(data.metrics)) {
    for (const [expr, r] of Object.entries(m.thresholds || {})) {
      if (expr === 'max>=0') continue;
      filas.push({ metrica, umbral: expr, cumple: r.ok });
    }
  }
  return filas;
}

function puntoIncumplimiento(data) {
  if (PERFIL !== 'estres') return null;
  const filas = [];
  for (const t of ESCALONES) {
    const p95 = valor(data, `http_req_duration{escalon:${t},clase:negocio}`, 'p(95)');
    const r5 = valor(data, `tasa_5xx{escalon:${t}}`, 'rate');
    const n = valor(data, `http_req_duration{escalon:${t},clase:negocio}`, 'count');
    if (!n) continue;
    const ok = ((data.metrics[`http_req_duration{escalon:${t},clase:negocio}`].thresholds || {})[UMBRAL_P95] || {}).ok !== false
      && ((data.metrics[`tasa_5xx{escalon:${t}}`] || { thresholds: {} }).thresholds[UMBRAL_5XX] || {}).ok !== false;
    filas.push({ tasa_rps: t, peticiones: n, p95_ms: p95, tasa_5xx: r5, cumple_slo: ok });
  }
  const primero = filas.find((f) => !f.cumple_slo);
  return { escalones: filas, primer_escalon_incumplido_rps: primero ? primero.tasa_rps : null, ultimo_escalon_que_cumple_rps: (filas.filter((f) => f.cumple_slo).pop() || {}).tasa_rps || null };
}

function fmt(n, dec = 2) {
  return n === null || n === undefined ? '-' : Number(n).toFixed(dec);
}

export function handleSummary(data) {
  const cumple = umbrales(data);
  const estres = puntoIncumplimiento(data);
  const resumen = {
    tipo_evidencia: 'carga directa k6 -> Auditorías representando 3 orígenes (NO es integración por emisores)',
    perfil: PERFIL,
    corrida_formal: FORMAL,
    motivo_no_formal: FORMAL ? null : (PERFIL !== 'base' ? `perfil ${PERFIL}` : (SLO.estado !== 'acordado' ? `SLO ${SLO.version} ${SLO.estado}` : `condiciones modificadas: ${condicionesModificadas.join(', ')}`)),
    slo: { version: SLO.version, estado: SLO.estado, acordado_por: SLO.acordado_por, fecha_acuerdo: SLO.fecha_acuerdo },
    base_url: BASE_URL,
    fin: new Date().toISOString(),
    configuracion: { tasa_rps: TASA, calentamiento: CALENTAMIENTO, rampa: RAMPA, sostenida: SOSTENIDA, mezcla: MEZCLA, mezcla_lectura: MEZCLA_LECTURA, max_reintentos: MAX_REINTENTOS, timeout: TIMEOUT, vus_max: VUS_MAX, estres: PERFIL === 'estres' ? ESTRES : undefined },
    metricas: {
      peticiones_http: valor(data, 'http_reqs', 'count'),
      p95_ms_todas: valor(data, 'http_req_duration', 'p(95)'),
      p95_ms_sostenida_negocio: valor(data, 'http_req_duration{fase:sostenida,clase:negocio}', 'p(95)'),
      p95_ms_sostenida_escritura: valor(data, 'http_req_duration{fase:sostenida,tipo:escritura}', 'p(95)'),
      p95_ms_sostenida_lectura: valor(data, 'http_req_duration{fase:sostenida,tipo:lectura}', 'p(95)'),
      tasa_5xx: valor(data, 'tasa_5xx', 'rate'),
      tasa_5xx_sostenida: valor(data, 'tasa_5xx{fase:sostenida}', 'rate'),
      tasa_errores_transporte: valor(data, 'tasa_errores_transporte', 'rate'),
      errores_fixture: valor(data, 'errores_fixture', 'count') || 0,
      errores_negocio: valor(data, 'errores_negocio', 'count') || 0,
      errores_4xx_otros: valor(data, 'errores_4xx_otros', 'count') || 0,
      eventos_creados_201: valor(data, 'eventos_creados_201', 'count') || 0,
      reintentos: valor(data, 'reintentos', 'count') || 0,
      reintentos_deduplicados_200: valor(data, 'reintentos_deduplicados_200', 'count') || 0,
      eventos_sin_confirmar: valor(data, 'eventos_sin_confirmar', 'count') || 0,
    },
    umbrales: cumple,
    estres,
  };
  const ok = cumple.every((f) => f.cumple);
  let md = `# Resultado k6 Auditorías — perfil ${PERFIL}\n\n`;
  md += `- Tipo de evidencia: ${resumen.tipo_evidencia}\n`;
  md += `- Corrida formal: **${FORMAL ? 'sí' : 'NO'}**${FORMAL ? '' : ` (${resumen.motivo_no_formal})`}\n`;
  md += `- SLO v${SLO.version} (${SLO.estado}); umbrales: **${ok ? 'CUMPLEN' : 'NO CUMPLEN'}**\n`;
  md += `- Destino: ${BASE_URL}; fin ${resumen.fin}\n\n`;
  md += '| Métrica | Valor |\n|---|---|\n';
  const m = resumen.metricas;
  md += `| Peticiones HTTP | ${m.peticiones_http} |\n| p95 todas (ms) | ${fmt(m.p95_ms_todas)} |\n| p95 sostenida negocio (ms) | ${fmt(m.p95_ms_sostenida_negocio)} |\n`;
  md += `| Tasa 5xx (5xx/respuestas) | ${fmt(m.tasa_5xx === null ? null : m.tasa_5xx * 100, 3)} % |\n| Tasa errores de transporte | ${fmt(m.tasa_errores_transporte === null ? null : m.tasa_errores_transporte * 100, 3)} % |\n`;
  md += `| Errores fixture 401/403/422 | ${m.errores_fixture} |\n| Errores de negocio | ${m.errores_negocio} |\n| Otros 4xx | ${m.errores_4xx_otros} |\n`;
  md += `| Eventos creados 201 | ${m.eventos_creados_201} |\n| Reintentos / deduplicados 200 | ${m.reintentos} / ${m.reintentos_deduplicados_200} |\n| Eventos sin confirmar | ${m.eventos_sin_confirmar} |\n\n`;
  md += '| Umbral | Resultado |\n|---|---|\n';
  for (const f of cumple) md += `| \`${f.metrica}\` ${f.umbral} | ${f.cumple ? 'cumple' : 'NO cumple'} |\n`;
  if (estres) {
    md += '\n| Escalón (rps) | Peticiones | p95 (ms) | 5xx | SLO |\n|---|---|---|---|---|\n';
    for (const f of estres.escalones) md += `| ${f.tasa_rps} | ${f.peticiones} | ${fmt(f.p95_ms)} | ${fmt(f.tasa_5xx * 100, 3)} % | ${f.cumple_slo ? 'cumple' : 'NO'} |\n`;
    md += `\nÚltimo escalón que cumple: ${estres.ultimo_escalon_que_cumple_rps ?? '-'} rps; primer incumplimiento: ${estres.primer_escalon_incumplido_rps === null ? 'no alcanzado (subir TASA_MAXIMA)' : `${estres.primer_escalon_incumplido_rps} rps`}.\n`;
  }
  return {
    stdout: `\n${md}\n`,
    [`${RESULTADOS_DIR}/resumen.md`]: md,
    [`${RESULTADOS_DIR}/resumen.json`]: JSON.stringify(resumen, null, 2),
    [`${RESULTADOS_DIR}/k6-summary.json`]: JSON.stringify(data, null, 2),
  };
}
