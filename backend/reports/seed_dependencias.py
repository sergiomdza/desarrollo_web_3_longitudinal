"""Datos de prueba para correr Reportes con sus dependencias y para la prueba de carga.

Corre dentro del cluster como Job (k8s/semilla.yaml). Se puede repetir: los registros
tienen identificadores fijos, así que no se duplican ni se borra lo que ya exista.

- Un usuario Admin en Usuarios, creado por su API.
- Activos en la base de Categorías y solicitudes en la de Préstamos. Se insertan directo
  en Mongo porque sus API no permiten crear el historial (fechas pasadas, devueltos...).
- Reportes históricos en nuestra colección.
"""

import os
import random
from datetime import datetime, timedelta, timezone

import httpx
from bson import ObjectId
from pymongo import MongoClient, UpdateOne

N_ACTIVOS = int(os.getenv("SEMILLA_ACTIVOS", "200"))
N_PRESTAMOS = int(os.getenv("SEMILLA_PRESTAMOS", "300"))
N_REPORTES = int(os.getenv("SEMILLA_REPORTES", "5000"))

CATEGORIAS = ["Tecnología", "Infraestructura de red", "Mobiliario", "Audiovisual", "Laboratorio"]
UBICACIONES = ["Laboratorio de Cómputo A", "Aula 204", "Biblioteca", "Site principal", "Auditorio"]
TIPOS = ["uso_activos", "prestamos", "inventario", "mantenimiento"]

azar = random.Random(3)  # semilla fija: mismos datos en todas las máquinas
ahora = datetime.now(timezone.utc).replace(microsecond=0)


def _id(serie: int, n: int) -> ObjectId:
    """ObjectId determinista, para que repetir la semilla no duplique."""
    return ObjectId(f"{serie:08x}{n:016x}")


def insertar(coleccion, documentos: list[dict]) -> None:
    ops = [UpdateOne({"_id": d["_id"]}, {"$setOnInsert": d}, upsert=True) for d in documentos]
    nuevos = coleccion.bulk_write(ops, ordered=False).upserted_count
    print(f"{coleccion.full_name}: {nuevos} nuevos, {coleccion.estimated_document_count()} en total")


def usuario_admin() -> None:
    respuesta = httpx.post(
        f"{os.environ['USUARIOS_URL']}/usuarios/create",
        json={
            "nombre": "Reportes",
            "apellido": "Demo",
            "email": os.environ["DEMO_EMAIL"],
            "password": os.environ["DEMO_PASSWORD"],
            "role": "Admin",
        },
        timeout=10,
    )
    if respuesta.status_code not in (201, 409):  # 409: ya existía
        respuesta.raise_for_status()
    print(f"Usuario demo: HTTP {respuesta.status_code}")


def activos() -> list[dict]:
    return [
        {
            "_id": _id(0xA, n),
            "codigo": f"SEM-{n:04d}",
            "nombre": f"Activo de prueba {n}",
            "categoria": {"nombre": azar.choice(CATEGORIAS)},
            "ubicacion": {"nombre": azar.choice(UBICACIONES), "sede": "Campus Norte", "piso": 1},
            "estado": azar.choices(["libre", "prestado"], [65, 35])[0],
            "valor_adquisicion": round(azar.uniform(500, 30000), 2),
        }
        for n in range(1, N_ACTIVOS + 1)
    ]


def prestamos() -> list[dict]:
    documentos = []
    for n in range(1, N_PRESTAMOS + 1):
        creado = ahora - timedelta(days=azar.randint(0, 120), hours=azar.randint(0, 23))
        recibe = creado + timedelta(days=1)
        devuelve = recibe + timedelta(days=azar.randint(1, 21))
        aprobacion, estado = azar.choices(
            [
                ("Pending", "Requested"),
                ("Approved", "Lended"),
                ("Approved", "Completed"),
                ("Denied", "Completed"),
            ],
            [15, 30, 45, 10],
        )[0]
        documentos.append(
            {
                "_id": _id(0xB, n),
                "id_solicitante": str(_id(0xC, azar.randint(1, 30))),
                "id_responsable": str(_id(0xC, azar.randint(1, 30))),
                "id_activos": azar.sample(range(1, N_ACTIVOS + 1), azar.randint(1, 3)),
                "approval": aprobacion,
                "status": estado,
                "receive_date": recibe,
                "return_date": devuelve,
                "created_at": creado,
                "reviewed_at": None if aprobacion == "Pending" else recibe,
                "reviewed_by": None,
                "completed_at": devuelve if estado == "Completed" else None,
            }
        )
    return documentos


def reportes() -> list[dict]:
    documentos = []
    for n in range(1, N_REPORTES + 1):
        fin = ahora - timedelta(days=azar.randint(0, 700), minutes=azar.randint(0, 1440))
        tipo = azar.choice(TIPOS)
        documentos.append(
            {
                "_id": _id(0xD, n),
                "titulo": f"Reporte histórico {n} ({tipo})",
                "tipo": tipo,
                "descripcion": "Generado por la semilla de datos.",
                "periodo_inicio": fin - timedelta(days=30),
                "periodo_fin": fin,
                "generado_por": "semilla",
                "metricas": {
                    "total_prestamos": azar.randint(10, 400),
                    "tasa_ocupacion": round(azar.random(), 2),
                },
                "creado_en": fin,
            }
        )
    return documentos


if __name__ == "__main__":
    mongo = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=10000)
    usuario_admin()
    insertar(mongo["equipo_2"]["activos"], activos())
    insertar(mongo["database_proyecto"]["requests"], prestamos())
    insertar(mongo[os.environ["MONGO_DB"]][os.environ["MONGO_COLLECTION"]], reportes())
