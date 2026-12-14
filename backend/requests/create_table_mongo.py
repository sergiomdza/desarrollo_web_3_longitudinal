import os
import pymongo
from dotenv import load_dotenv

load_dotenv()

MONGO_USER = os.getenv("MONGO_USER")
MONGO_PASSWORD = os.getenv("MONGO_PASSWORD")
MONGO_HOST = os.getenv("MONGO_HOST")
MONGO_PORT = os.getenv("MONGO_PORT")
MONGO_DB = os.getenv("MONGO_DB")

client = pymongo.MongoClient(f"mongodb://{MONGO_USER}:{MONGO_PASSWORD}@{MONGO_HOST}:{MONGO_PORT}/?authSource=admin")

theDatabase = client[MONGO_DB]

column = theDatabase["requests"]

tableInserts = [
    {
    "id_solicitante": "66f123456789abcdef000101",
	"id_responsable": "66f123456789abcdef000001",
	"id_activos": ["66f0d0b5e0f1d3d4ab000001"],
	"approval": "Pending",
	"status": "Requested",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": None,
	"reviewed_by": None,
	"completed_at": None
    },
    {
    "id_solicitante": "66f123456789abcdef000102",
	"id_responsable": "66f123456789abcdef000002",
	"id_activos": ["66f0d0b5e0f1d3d4ab000002"],
	"approval": "Denied",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-09-29T12:00:00.000Z"
    },
    {
    "id_solicitante": "66f123456789abcdef000110",
	"id_responsable": "66f123456789abcdef000010",
	"id_activos": ["66f0d0b5e0f1d3d4ab000003"],
	"approval": "Approved",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-10-01T10:00:00.000Z"
    },
    {
    "id_solicitante": "66f123456789abcdef000110",
	"id_responsable": "66f123456789abcdef000010",
	"id_activos": ["66f0d0b5e0f1d3d4ab000004"],
	"approval": "Approved",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-10-01T10:00:00.000Z"
    },
    {
    "id_solicitante": "66f123456789abcdef000105",
	"id_responsable": "66f123456789abcdef000005",
	"id_activos": ["66f0d0b5e0f1d3d4ab000005"],
	"approval": "Approved",
	"status": "Lended",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": None
    },
    {
    "id_solicitante": "66f123456789abcdef000104",
	"id_responsable": "66f123456789abcdef000004",
	"id_activos": ["66f0d0b5e0f1d3d4ab000006"],
	"approval": "Pending",
	"status": "Requested",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": None,
	"reviewed_by": None,
	"completed_at": None
    },
    {
    "id_solicitante": "66f123456789abcdef000108",
	"id_responsable": "66f123456789abcdef000008",
	"id_activos": ["66f0d0b5e0f1d3d4ab000007"],
	"approval": "Approved",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-10-01T10:00:00.000Z"
    },
    {
    "id_solicitante": "66f123456789abcdef000106",
	"id_responsable": "66f123456789abcdef000006",
	"id_activos": ["66f0d0b5e0f1d3d4ab000008"],
	"approval": "Denied",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-09-29T12:00:00.000Z"
    },
    {
    "id_solicitante": "66f123456789abcdef000107",
	"id_responsable": "66f123456789abcdef000007",
	"id_activos": ["66f0d0b5e0f1d3d4ab000009"],
	"approval": "Approved",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-10-01T10:00:00.000Z"
    },
    {
    "id_solicitante": "66f123456789abcdef000109",
	"id_responsable": "66f123456789abcdef000009",
	"id_activos": ["66f0d0b5e0f1d3d4ab000010"],
	"approval": "Denied",
	"status": "Completed",
	"receive_date": "2026-09-30T10:46:00.000Z",
	"return_date": "2026-10-01T10:46:00.000Z",
	"created_at": "2026-09-29T08:00:00.000Z",
	"reviewed_at": "2026-09-29T12:00:00.000Z",
	"reviewed_by": "66f123456789abcdef000200",
	"completed_at": "2026-09-29T12:00:00.000Z"
    }
]

x = column.insert_many(tableInserts)
print(x.inserted_ids)

print(theDatabase.list_collection_names())
