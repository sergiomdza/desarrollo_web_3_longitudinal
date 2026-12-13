"""Estado de negocio FICTICIO de cada emisor simulado.

Cada operación primero modifica el estado en memoria ("confirma" el cambio) y
después produce el evento con el contrato compartido (``app.models``), tal como
deben hacerlo los equipos reales: emitir DESPUÉS de confirmar y capturar el
snapshot ANTES de eliminar. Los datos son deterministas para una misma semilla.
Los IDs de evento son UUID4 nuevos por operación (no por intento).
"""

import random
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from app.models import ACCIONES_POR_MODULO, Accion, AuditoriaCreate, Modulo

ROLES = ["Usuario", "Mod", "Admin"]          # catálogo leído del código de Usuarios (solo lectura)
NOMBRES = ["Ana", "Luis", "Marta", "Jorge", "Sofía", "Raúl", "Elena", "Iván"]
PRODUCTOS = ["Proyector", "Laptop", "Cámara", "Micrófono", "Tripié", "Cable HDMI", "Bocina", "Tableta"]
CATEGORIAS = ["Audiovisual", "Cómputo", "Accesorios", "Fotografía"]
UBICACIONES = ["Almacén A", "Almacén B", "Laboratorio 3", "Biblioteca"]


class ErrorNegocio(Exception):
    def __init__(self, estado: int, detalle: str):
        super().__init__(detalle)
        self.estado, self.detalle = estado, detalle


def ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Negocio:
    """Base: estado en memoria, NO durable (se pierde al reiniciar el pod)."""

    prefijo = "recurso"

    def __init__(self, modulo: Modulo, semilla: int = 1, generar_id=None):
        self.modulo = modulo
        self.rng = random.Random(f"{modulo.value}:{semilla}")
        self.registros: dict[str, dict] = {}
        self._secuencia = 0
        self._generar_id = generar_id or (lambda: str(uuid4()))
        self.sembrar()

    def nuevo_id(self) -> str:
        self._secuencia += 1
        return f"{self.prefijo}-sim-{self._secuencia}"

    def elegir_existente(self, recurso_id, condicion=lambda r: True):
        if recurso_id is not None:
            registro = self.registros.get(recurso_id)
            if registro is None:
                raise ErrorNegocio(404, f"{recurso_id} no existe en el estado simulado")
            if not condicion(registro):
                raise ErrorNegocio(409, f"{recurso_id} no está en un estado válido para la acción")
            return recurso_id
        candidatos = sorted(k for k, r in self.registros.items() if condicion(r))
        if not candidatos:
            raise ErrorNegocio(409, "No hay recursos simulados en estado válido para la acción")
        return self.rng.choice(candidatos)

    def operar(self, accion: Accion, actor_id: str, recurso_id: str | None = None, datos: dict | None = None):
        """Aplica la operación y devuelve (evento, negocio). El evento ya es válido para el contrato."""
        accion = Accion(accion)
        if accion not in ACCIONES_POR_MODULO[self.modulo]:
            raise ErrorNegocio(422, f"La acción {accion} no pertenece al módulo {self.modulo}")
        recurso_id, detalles, resumen = getattr(self, f"_{accion.value}")(actor_id, recurso_id, datos or {})
        detalles["simulacion"] = True
        evento = {
            "id_evento": self._generar_id(), "modulo": self.modulo.value, "accion": accion.value,
            "actor_id": actor_id, "recurso_id": recurso_id, "fecha": ahora_iso(), "detalles": detalles,
        }
        AuditoriaCreate.model_validate(evento)   # el simulador no puede salirse del contrato compartido
        return evento, {"simulacion": True, "aplicado": True, "recurso_id": recurso_id, **resumen}

    def estado(self) -> dict:
        return {"simulacion": True, "modulo": self.modulo.value, "registros": deepcopy(self.registros)}


class NegocioUsuarios(Negocio):
    prefijo = "usuario"

    def sembrar(self):
        for _ in range(4):
            self.registros[self.nuevo_id()] = {"nombre": self.rng.choice(NOMBRES),
                                               "rol": self.rng.choice(ROLES), "activo": True}

    def _crear(self, actor_id, recurso_id, datos):
        if recurso_id in self.registros:
            raise ErrorNegocio(409, f"{recurso_id} ya existe")
        recurso_id = recurso_id or self.nuevo_id()
        rol = datos.get("rol", self.rng.choice(ROLES))
        if rol not in ROLES:
            raise ErrorNegocio(422, f"Rol desconocido; use uno de {ROLES}")
        self.registros[recurso_id] = {"nombre": self.rng.choice(NOMBRES), "rol": rol, "activo": True}
        return recurso_id, {"despues": deepcopy(self.registros[recurso_id])}, {"estado": "creado"}

    def _eliminar(self, actor_id, recurso_id, datos):
        recurso_id = self.elegir_existente(recurso_id)
        antes = deepcopy(self.registros[recurso_id])      # snapshot ANTES de eliminar
        del self.registros[recurso_id]
        return recurso_id, {"antes": antes}, {"estado": "eliminado"}

    def _cambiar_rol(self, actor_id, recurso_id, datos):
        recurso_id = self.elegir_existente(recurso_id)
        anterior = self.registros[recurso_id]["rol"]
        nuevo = datos.get("rol") or self.rng.choice([r for r in ROLES if r != anterior])
        if nuevo not in ROLES or nuevo == anterior:
            raise ErrorNegocio(422, "El rol nuevo debe existir y ser distinto del actual")
        self.registros[recurso_id]["rol"] = nuevo
        return recurso_id, {"antes": {"rol": anterior}, "despues": {"rol": nuevo}}, {"estado": "rol_cambiado"}


class NegocioProductos(Negocio):
    prefijo = "producto"

    def _producto(self):
        return {"nombre": self.rng.choice(PRODUCTOS), "categoria": self.rng.choice(CATEGORIAS),
                "ubicacion": self.rng.choice(UBICACIONES), "cantidad": self.rng.randint(1, 40)}

    def sembrar(self):
        for _ in range(5):
            self.registros[self.nuevo_id()] = self._producto()

    def _crear(self, actor_id, recurso_id, datos):
        recurso_id = recurso_id or self.nuevo_id()
        if recurso_id in self.registros:
            raise ErrorNegocio(409, f"{recurso_id} ya existe")
        self.registros[recurso_id] = {**self._producto(), **{k: v for k, v in datos.items() if k in {"nombre", "categoria", "ubicacion"}}}
        return recurso_id, {"despues": deepcopy(self.registros[recurso_id])}, {"estado": "creado"}

    def _modificar(self, actor_id, recurso_id, datos):
        recurso_id = self.elegir_existente(recurso_id)
        antes = deepcopy(self.registros[recurso_id])
        cambios = {"ubicacion": self.rng.choice([u for u in UBICACIONES if u != antes["ubicacion"]]),
                   "cantidad": self.rng.randint(0, 40)}
        self.registros[recurso_id].update(cambios)
        return recurso_id, {"antes": {k: antes[k] for k in cambios}, "despues": cambios}, {"estado": "modificado"}

    def _eliminar(self, actor_id, recurso_id, datos):
        recurso_id = self.elegir_existente(recurso_id)
        antes = deepcopy(self.registros[recurso_id])
        del self.registros[recurso_id]
        return recurso_id, {"antes": antes}, {"estado": "eliminado"}


class NegocioPrestamos(Negocio):
    prefijo = "prestamo"

    def _productos(self):
        return sorted({f"producto-sim-{self.rng.randint(1, 60)}" for _ in range(self.rng.randint(1, 4))})

    def sembrar(self):
        for estado in ("solicitado", "solicitado", "aprobado"):
            self.registros[self.nuevo_id()] = {
                "solicitante_id": f"usuario-sim-{self.rng.randint(1, 30)}",
                "productos_ids": self._productos(), "estado": estado,
            }

    def _base(self, recurso_id, antes):
        registro = self.registros[recurso_id]
        return {"solicitante_id": registro["solicitante_id"], "productos_ids": list(registro["productos_ids"]),
                "antes": {"estado": antes}, "despues": {"estado": registro["estado"]}}

    def _solicitar(self, actor_id, recurso_id, datos):
        recurso_id = recurso_id or self.nuevo_id()
        if recurso_id in self.registros:
            raise ErrorNegocio(409, f"{recurso_id} ya existe")
        productos = datos.get("productos_ids") or self._productos()
        if not isinstance(productos, list) or not productos or not all(isinstance(p, str) for p in productos):
            raise ErrorNegocio(422, "productos_ids debe ser una lista no vacía de textos")
        # Quien solicita es el actor: el solicitante es el dueño del préstamo.
        self.registros[recurso_id] = {"solicitante_id": actor_id, "productos_ids": productos, "estado": "solicitado"}
        return recurso_id, self._base(recurso_id, "nuevo"), {"estado": "solicitado"}

    def _aprobar(self, actor_id, recurso_id, datos):
        recurso_id = self.elegir_existente(recurso_id, lambda r: r["estado"] == "solicitado")
        if self.registros[recurso_id]["solicitante_id"] == actor_id:
            raise ErrorNegocio(409, "El solicitante no puede aprobar su propio préstamo")
        self.registros[recurso_id]["estado"] = "aprobado"
        return recurso_id, self._base(recurso_id, "solicitado"), {"estado": "aprobado"}

    def _devolver(self, actor_id, recurso_id, datos):
        recurso_id = self.elegir_existente(recurso_id, lambda r: r["estado"] == "aprobado")
        self.registros[recurso_id]["estado"] = "devuelto"
        return recurso_id, self._base(recurso_id, "aprobado"), {"estado": "devuelto"}


NEGOCIOS = {Modulo.USUARIOS: NegocioUsuarios, Modulo.PRODUCTOS: NegocioProductos, Modulo.PRESTAMOS: NegocioPrestamos}


def crear_negocio(modulo: Modulo, semilla: int = 1, generar_id=None) -> Negocio:
    return NEGOCIOS[modulo](modulo, semilla, generar_id)
