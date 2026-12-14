import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate } from 'k6/metrics';

const REQUESTS = 'http://requests-service:8000/requests';
const USERS = 'http://users-service:8000';
const PRODUCTS = 'http://categorias-ubicaciones-service:8000';

const VUS = 20;
const ADMIN = { username: 'carga@equipo4.mx', password: 'carga-equipo-4' };

const errores5xx = new Rate('errores_5xx');

export const options = {
  stages: [
    { duration: '1m', target: 5 },
    { duration: '1m', target: VUS },
    { duration: '5m', target: VUS },
  ],
  thresholds: {
    http_req_duration: ['p(95)<1000'],
    errores_5xx: ['rate<0.01'],
  },
};

export function setup() {
  const usuario = { nombre: 'Carga', apellido: 'Equipo 4', email: ADMIN.username, role: 'Admin', password: ADMIN.password };
  http.post(`${USERS}/usuarios/create`, JSON.stringify(usuario), { headers: { 'Content-Type': 'application/json' } });

  const login = http.post(`${USERS}/auth/token`, ADMIN);
  const params = {
    headers: {
      'Content-Type': 'application/json',
      Cookie: `access_token="${login.cookies.access_token[0].value.replace(/"/g, '')}"`,
    },
  };
  const activos = [];

  for (let i = 0; i < VUS; i++) {
    const activo = {
      codigo: `CARGA-${Date.now()}-${i}`,
      nombre: `Activo de carga ${i}`,
      categoria: { nombre: 'Carga' },
      ubicacion: { nombre: 'Almacén', sede: 'Mérida' },
      valor_adquisicion: 100 + i,
    };
    activos.push(http.post(`${PRODUCTS}/activos`, JSON.stringify(activo), params).json('id'));
  }

  return { params, activos, responsable: http.get(`${USERS}/auth/validate`, params).json('id') };
}

let solicitud = null;

function leer(params) {
  return http.get(solicitud && Math.random() < 0.5 ? `${REQUESTS}/${solicitud.id}` : REQUESTS, params);
}

function escribir({ params, activos, responsable }) {
  let res;

  if (!solicitud) {
    const entrega = Date.now() + Math.floor(Math.random() * 10) * 86400000;

    res = http.post(REQUESTS, JSON.stringify({
      id_responsable: responsable,
      id_activos: [activos[(__VU - 1) % VUS]],
      receive_date: new Date(entrega).toISOString(),
      return_date: new Date(entrega + 86400000).toISOString(),
    }), params);
  } else if (solicitud.status === 'Requested') {
    res = http.put(`${REQUESTS}/${solicitud.id}/approval`, JSON.stringify({ decision: 'Approved' }), params);
  } else {
    res = http.put(`${REQUESTS}/${solicitud.id}/complete`, null, params);
  }

  if (res.status < 300) {
    solicitud = res.json('status') === 'Completed' ? null : res.json();
  }

  return res;
}

export default function (data) {
  const res = Math.random() < 0.7 ? leer(data.params) : escribir(data);

  errores5xx.add(res.status >= 500);
  check(res, { 'respuesta correcta': (r) => r.status < 300 });
  sleep(0.5 + Math.random());
}
