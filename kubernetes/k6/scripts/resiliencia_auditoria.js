import http from 'k6/http';
import { check } from 'k6';
import { registrarRespuesta } from './common.js';

const BASE_URL =
  __ENV.BASE_URL || 'http://notificaciones.proyecto-final.svc.cluster.local';
const auditState = __ENV.AUDIT_STATE;

if (auditState !== 'down' && auditState !== 'up') {
  throw new Error('AUDIT_STATE debe ser down o up');
}

const expectedStatus = auditState === 'down' ? 503 : 201;
const headers = { 'Content-Type': 'application/json' };

export const options = {
  tags: { testid: `auditoria-${auditState}` },
  thresholds: {
    errors_5xx: [auditState === 'down' ? 'rate>0.4' : 'rate<0.01'],
    checks: ['rate>0.99'],
  },
  vus: 1,
  iterations: 5,
};

export default function () {
  const recipient = `usuario-resiliencia-${__VU}-${__ITER}-${Date.now()}`;
  const codigo = `K6-R-${__VU}-${__ITER}-${Date.now()}`;
  const response = registrarRespuesta(
    http.post(
      `${BASE_URL}/notificaciones`,
      JSON.stringify({
        codigo,
        tipo: 'notificacion_general',
        canal: 'in_app',
        destinatario_id: recipient,
        titulo: 'Verificación de resiliencia K6',
        mensaje: 'Registro de prueba temporal.',
      }),
      { headers, tags: { name: 'POST /notificaciones' } },
    ),
  );

  check(response, {
    [`POST responde ${expectedStatus} con auditoría ${auditState}`]: (res) =>
      res.status === expectedStatus,
  });

  if (auditState === 'down') {
    check(response, {
      'la respuesta explica que auditorías no está disponible': (res) =>
        res.status === 503 &&
        res.json('detail') === 'El servicio de auditorías no está disponible.',
    });
    const list = registrarRespuesta(
      http.get(
        `${BASE_URL}/notificaciones?destinatario_id=${recipient}`,
        { tags: { name: 'GET /notificaciones?destinatario_id' } },
      ),
    );
    check(list, {
      'la notificación rechazada no se guardó': (res) =>
        res.status === 200 && res.json('total') === 0,
    });
    return;
  }

  if (response.status !== 201) return;

  const id = response.json('id');
  if (!id) return;

  const deleted = registrarRespuesta(
    http.del(`${BASE_URL}/notificaciones/${id}`, null, {
      headers,
      tags: { name: 'DELETE /notificaciones/{id}' },
    }),
  );
  check(deleted, {
    'se limpia la notificación de recuperación': (res) => res.status === 204,
  });
}
