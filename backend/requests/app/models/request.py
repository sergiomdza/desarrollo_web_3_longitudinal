from datetime import datetime
from bson import ObjectId
from pydantic import AliasChoices, BaseModel, Field, field_validator

class Requests(BaseModel):
    id: str | None = Field(default=None, validation_alias=AliasChoices("_id", "id"))
    id_activo: int | None = Field(default=None)
    name: str
    approved_state: bool
    receive_date: datetime
    return_date: datetime
    confirmation_state: str
    id_responsable: int
    model_config = {
        "json_schema_extra": {
            "example": {
                "id_activo": 1,
                "name": "example",
                "approved_state": True,
                "receive_date": "2026-09-30T10:46:00.000Z",
                "return_date": "2026-10-01T10:46:00.000Z",
                "confirmation_state": "pending",
                "id_responsable": 1
            }
        }
    }

    @field_validator("id", mode="before")
    @classmethod
    def convert_object_id(cls, value):
        if isinstance(value, ObjectId):
            return str(value)
        return value
