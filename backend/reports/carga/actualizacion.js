// 10 usuarios constantes durante 2 minutos. correr.sh actualiza el Deployment a los 30 s:
// ninguna petición debe fallar mientras se reemplazan los pods.
import { preparar, systemTags, usuario } from './comun.js';

export const options = {
  vus: 10,
  duration: '2m',
  thresholds: { errores_5xx: ['rate==0'], checks: ['rate==1'] },
  systemTags,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export const setup = preparar;
export default usuario;
