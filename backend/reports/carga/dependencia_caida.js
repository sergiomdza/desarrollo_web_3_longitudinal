// 20 VUs constantes durante 55 segundos. correr.sh tira Préstamos (0 réplicas) a los 12 s
// y lo regresa a los 32 s: debe haber errores controlados y después recuperación.
import { preparar, systemTags, usuario } from './comun.js';

export const options = {
  vus: 20,
  duration: '55s',
  thresholds: {
    errores_no_controlados: ['rate==0'], // todo 5xx debe ser nuestro JSON de dependencia
    http_req_duration: ['p(95)<3500'], // nadie se queda colgado
  },
  systemTags,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export const setup = preparar;
export default usuario;
