// Prueba principal: calentamiento, rampa y carga sostenida a 50 VUs. Verifica los SLOs.
import { preparar, systemTags, usuario } from './comun.js';

export const options = {
  stages: [
    { duration: '1m', target: 10 }, // calentamiento
    { duration: '2m', target: 50 }, // rampa
    { duration: '5m', target: 50 }, // carga sostenida
    { duration: '30s', target: 0 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<500'], // SLO 1
    errores_5xx: ['rate<0.01'], // SLO 2
    'http_req_duration{name:GET /reportes}': ['p(95)<500'],
    'http_req_duration{name:GET /reportes/{id}}': ['p(95)<500'],
    'http_req_duration{name:GET /estadisticas/prestamos}': ['p(95)<500'],
    'http_req_duration{name:GET /estadisticas/activos}': ['p(95)<500'],
    'http_req_duration{name:GET /estadisticas/resumen}': ['p(95)<500'],
    'http_req_duration{name:POST /reportes}': ['p(95)<500'],
    'http_req_duration{name:POST /reportes/generar}': ['p(95)<500'],
  },
  systemTags,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export const setup = preparar;
export default usuario;
