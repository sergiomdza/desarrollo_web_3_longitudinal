// Acciones de un usuario de Reportes, compartidas por las pruebas.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate } from 'k6/metrics';

const API = __ENV.API_URL;
const USUARIOS = __ENV.USUARIOS_URL;
const TIPOS = ['uso_activos', 'prestamos', 'inventario', 'mantenimiento'];
const GENERABLES = ['uso_activos', 'prestamos', 'inventario'];

export const errores5xx = new Rate('errores_5xx');
// Un 502/503/504 nuestro siempre trae JSON que dice qué dependencia falló.
export const erroresNoControlados = new Rate('errores_no_controlados');

// Sin la etiqueta `url` (distinta en cada petición) k6 no acumula una serie por cada ID.
export const systemTags = ['status', 'method', 'name', 'scenario', 'expected_response'];

const azar = (lista) => lista[Math.floor(Math.random() * lista.length)];
const entero = (min, max) => min + Math.floor(Math.random() * (max - min + 1));

// Inicia sesión en Usuarios y junta IDs reales para consultar.
export function preparar() {
  const login = http.post(`${USUARIOS}/auth/token`, {
    username: __ENV.DEMO_EMAIL,
    password: __ENV.DEMO_PASSWORD,
  });
  const cookie = login.cookies.access_token;
  if (!cookie) throw new Error(`No se pudo iniciar sesión: HTTP ${login.status}`);
  const token = cookie[0].value.replace(/"/g, '').replace(/^Bearer(%20| )/, '');
  const ids = [];
  for (let skip = 0; skip < 1000; skip += 200) {
    http.get(`${API}/reportes?limit=200&skip=${skip}`).json().forEach((r) => ids.push(r.id));
  }
  return { token, ids };
}

function registrar(respuesta, esperado) {
  const es5xx = respuesta.status >= 500 || respuesta.status === 0;
  errores5xx.add(es5xx);
  let controlado = true;
  if (es5xx) {
    try {
      controlado = !!respuesta.json('dependencia');
    } catch (_) {
      controlado = false;
    }
  }
  erroresNoControlados.add(!controlado);
  check(respuesta, { 'código esperado': (r) => r.status === esperado });
}

function periodo() {
  const fin = new Date(Date.now() - entero(0, 60) * 86400000);
  const inicio = new Date(fin.getTime() - entero(7, 90) * 86400000);
  return { periodo_inicio: inicio.toISOString(), periodo_fin: fin.toISOString() };
}

const creados = []; // por VU: cada usuario solo elimina reportes que él creó

// [peso, función]. 70 % lecturas, 30 % escrituras.
const ACCIONES = [
  [30, (d, p) => {
    const filtro = Math.random() < 0.6 ? `&tipo=${azar(TIPOS)}` : '';
    const url = `${API}/reportes?limit=${azar([10, 20, 50])}&skip=${entero(0, 10) * 20}${filtro}`;
    registrar(http.get(url, p('GET /reportes')), 200);
  }],
  [20, (d, p) => registrar(http.get(`${API}/reportes/${azar(d.ids)}`, p('GET /reportes/{id}')), 200)],
  [8, (d, p) => registrar(http.get(`${API}/estadisticas/prestamos`, p('GET /estadisticas/prestamos')), 200)],
  [8, (d, p) => registrar(http.get(`${API}/estadisticas/activos`, p('GET /estadisticas/activos')), 200)],
  [4, (d, p) => registrar(http.get(`${API}/estadisticas/resumen`, p('GET /estadisticas/resumen')), 200)],
  [14, (d, p) => {
    const cuerpo = {
      titulo: `Reporte de carga ${__VU}-${__ITER}`,
      tipo: azar(TIPOS),
      generado_por: `usuario${__VU}`,
      metricas: { total_prestamos: entero(1, 400), tasa_ocupacion: Math.random() },
      ...periodo(),
    };
    const r = http.post(`${API}/reportes`, JSON.stringify(cuerpo), p('POST /reportes'));
    registrar(r, 201);
    if (r.status === 201) creados.push(r.json('id'));
  }],
  [5, (d, p) => {
    const cuerpo = { titulo: `Generado ${__VU}-${__ITER}`, tipo: azar(GENERABLES), ...periodo() };
    registrar(http.post(`${API}/reportes/generar`, JSON.stringify(cuerpo), p('POST /reportes/generar')), 201);
  }],
  [7, (d, p) => {
    const cuerpo = { descripcion: `Actualizado por el VU ${__VU}` };
    registrar(http.put(`${API}/reportes/${azar(d.ids)}`, JSON.stringify(cuerpo), p('PUT /reportes/{id}')), 200);
  }],
  [4, (d, p) => {
    if (!creados.length) return;
    const r = http.del(`${API}/reportes/${creados[0]}`, null, p('DELETE /reportes/{id}'));
    registrar(r, 204);
    if (r.status === 204) creados.shift();
  }],
];

export function usuario(datos) {
  const params = (name) => ({
    headers: {
      Authorization: `Bearer ${datos.token}`,
      'Content-Type': 'application/json',
      'X-Request-Id': `k6-${__VU}-${__ITER}-${Date.now()}`,
    },
    tags: { name },
    timeout: '15s',
  });
  let sorteo = Math.random() * 100;
  for (const [peso, accion] of ACCIONES) {
    sorteo -= peso;
    if (sorteo < 0) {
      accion(datos, params);
      break;
    }
  }
  sleep(0.5 + Math.random());
}
