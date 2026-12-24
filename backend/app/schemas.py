import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_serializer


class UploadResponse(BaseModel):
    call_id: uuid.UUID
    status: str


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class TicketResponse(BaseModel):
    ticket: str
    expires_in: int


class CallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    language: str
    duration: float
    status: str
    created_at: datetime

    @field_serializer("created_at")
    def _as_utc(self, value: datetime) -> str:
        """The column is naive UTC. Say so, or browsers read it as local time."""
        return value.replace(tzinfo=UTC).isoformat()
