// Prueba de estrés: escalones de 90 segundos para encontrar con cuántos VUs dejan de
// cumplirse los SLOs. Los umbrales en rojo son el resultado buscado, no un error.
import { preparar, systemTags, usuario } from './comun.js';

const ESCALONES = [50, 100, 150, 200];

const scenarios = {};
const thresholds = {};
ESCALONES.forEach((vus, i) => {
  scenarios[`e${vus}`] = {
    executor: 'constant-vus',
    vus,
    duration: '90s',
    startTime: `${i * 90}s`,
    gracefulStop: '0s',
    tags: { escalon: `${vus}` },
  };
  thresholds[`http_req_duration{escalon:${vus}}`] = ['p(95)<500'];
  thresholds[`errores_5xx{escalon:${vus}}`] = ['rate<0.01'];
  thresholds[`http_reqs{escalon:${vus}}`] = ['count>0']; // para que aparezca en el resumen
});

export const options = {
  scenarios,
  thresholds,
  systemTags,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export const setup = preparar;
export default usuario;
