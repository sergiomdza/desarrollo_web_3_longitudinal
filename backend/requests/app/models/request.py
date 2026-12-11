from datetime import datetime, timezone
from enum import Enum
from bson import ObjectId
from pydantic import AliasChoices, BaseModel, Field, field_validator

class ApprovalState(str, Enum):
    APPROVED = "Approved"
    DENIED = "Denied"
    PENDING = "Pending"

class RequestStatus(str, Enum):
    REQUESTED = "Requested"
    LENDED = "Lended"
    COMPLETED = "Completed"

class Requests(BaseModel):
    id: str | None = Field(default=None, validation_alias=AliasChoices("_id", "id"))

    id_responsable: int
    id_aprobador: int
    id_activos: list[int] = Field(..., min_length=1)

    approval: ApprovalState = Field(default=ApprovalState.PENDING)
    status: RequestStatus = Field(default=RequestStatus.REQUESTED)
    receive_date: datetime
    return_date: datetime

    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    reviewed_at: datetime | None = Field(default=None)
    completed_at: datetime | None = Field(default=None)

    model_config = {
        "json_schema_extra": {
            "example": {
                "id_responsable": 1,
                "id_responsable": 2,
                "id_activos": [1, 2],
                "approval": "Pending",
                "status": "Requested",
                "receive_date": "2026-09-30T10:46:00.000Z",
                "return_date": "2026-10-01T10:46:00.000Z",
                "created_at": "2026-09-29T08:00:00.000Z",
                "reviewed_at": None,
                "completed_at": None
            }
        }
    }

    @field_validator("id", mode="before")
    @classmethod
    def convert_object_id(cls, value):
        if isinstance(value, ObjectId):
            return str(value)
        return value
