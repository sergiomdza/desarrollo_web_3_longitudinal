// Mezcla operaciones CRUD con datos variables. TARGET_VUS permite comparar
// ejecuciones independientes (por ejemplo, 10, 30 y 50 VUs).
import { flujoCrud } from './common.js';

const targetVUs = Number(__ENV.TARGET_VUS || 30);
if (!Number.isInteger(targetVUs) || targetVUs < 1) {
  throw new Error('TARGET_VUS debe ser un entero positivo');
}

export const options = {
  tags: {
    testid: __ENV.TEST_ID || `load-${targetVUs}`,
  },
  stages: [
    { duration: '30s', target: Math.min(5, targetVUs) },
    { duration: '30s', target: Math.min(5, targetVUs) },
    { duration: '30s', target: targetVUs },
    { duration: '3m', target: targetVUs },
    { duration: '30s', target: 0 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<1000'],
    errors_5xx: ['rate<0.01'],
    checks: ['rate>0.98'],
  },
};

export default function () {
  flujoCrud(0.5);
}
