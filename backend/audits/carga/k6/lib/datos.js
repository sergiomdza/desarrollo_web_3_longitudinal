// Generación de eventos de negocio variados para POST /auditorias.
// Los nombres de campos/enums se VERIFICAN contra /openapi.json en setup()
// (auditorias.js -> verificarContrato); este archivo no define un segundo contrato,
// solo produce datos de ejemplo válidos para él.

export const ACCIONES_POR_MODULO = {
  usuarios: ['crear', 'eliminar', 'cambiar_rol'],
  productos: ['crear', 'modificar', 'eliminar'],
  prestamos: ['solicitar', 'aprobar', 'devolver'],
};
export const CAMPOS_EVENTO = ['id_evento', 'modulo', 'accion', 'actor_id', 'recurso_id', 'fecha', 'detalles'];

const ROLES = ['Usuario', 'Mod', 'Admin'];
const PRODUCTOS = ['Proyector', 'Laptop', 'Cámara', 'Micrófono', 'Tripié', 'Cable HDMI', 'Bocina', 'Tableta'];
const CATEGORIAS = ['Audiovisual', 'Cómputo', 'Accesorios', 'Fotografía'];
const UBICACIONES = ['Almacén A', 'Almacén B', 'Laboratorio 3', 'Biblioteca'];

export function elegir(lista) {
  return lista[Math.floor(Math.random() * lista.length)];
}

export function entero(min, max) {
  return min + Math.floor(Math.random() * (max - min + 1));
}

export function elegirPonderado(pesos) {
  // pesos: {clave: peso}. Devuelve una clave con probabilidad proporcional.
  const total = Object.values(pesos).reduce((a, b) => a + b, 0);
  let r = Math.random() * total;
  for (const [clave, peso] of Object.entries(pesos)) {
    r -= peso;
    if (r <= 0) return clave;
  }
  return Object.keys(pesos)[0];
}

// Fecha ISO 8601 con zona: la mayoría en UTC y algunas en -06:00, como emitirían
// servicios configurados en distintas zonas.
function fechaConZona(ahora) {
  if (Math.random() < 0.7) return ahora.toISOString();
  const local = new Date(ahora.getTime() - 6 * 3600 * 1000);
  return local.toISOString().replace('Z', '-06:00');
}

function detalles(modulo, accion, recursoId) {
  if (modulo === 'usuarios') {
    if (accion === 'cambiar_rol') {
      const antes = elegir(ROLES);
      const despues = elegir(ROLES.filter((r) => r !== antes));
      return { antes: { rol: antes }, despues: { rol: despues } };
    }
    const snapshot = { rol: elegir(ROLES), estado: accion === 'crear' ? 'activo' : 'inactivo' };
    return accion === 'crear' ? { despues: snapshot } : { antes: snapshot };
  }
  if (modulo === 'productos') {
    const producto = { nombre: elegir(PRODUCTOS), categoria: elegir(CATEGORIAS), ubicacion: elegir(UBICACIONES), cantidad: entero(1, 40) };
    if (accion === 'crear') return { despues: producto };
    if (accion === 'eliminar') return { antes: producto };
    return { antes: producto, despues: { ...producto, cantidad: entero(0, 40), ubicacion: elegir(UBICACIONES) } };
  }
  const estados = { solicitar: ['nuevo', 'solicitado'], aprobar: ['solicitado', 'aprobado'], devolver: ['prestado', 'completado'] }[accion];
  const productos = Array.from({ length: entero(1, 4) }, () => `producto-${entero(1, 5000)}`);
  return {
    solicitante_id: `usuario-${entero(1, 2000)}`,
    productos_ids: productos,
    antes: { estado: estados[0] },
    despues: { estado: estados[1] },
    referencia: recursoId,
  };
}

// Evento de negocio NUEVO: UUID y fecha nuevos. Un reintento debe reenviar el
// mismo cuerpo (mismo id_evento y fecha), nunca llamar otra vez a esta función.
export function nuevoEvento(modulo, actorId) {
  const accion = elegir(ACCIONES_POR_MODULO[modulo]);
  const prefijo = { usuarios: 'usuario', productos: 'producto', prestamos: 'prestamo' }[modulo];
  const recursoId = `${prefijo}-${entero(1, 50000)}`;
  return {
    id_evento: crypto.randomUUID(),
    modulo,
    accion,
    actor_id: actorId,
    recurso_id: recursoId,
    fecha: fechaConZona(new Date()),
    detalles: detalles(modulo, accion, recursoId),
  };
}
