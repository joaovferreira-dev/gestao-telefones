from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    phone_normalized: str
    name: str | None
    location_status: str
    created_at: datetime

class AttemptCreate(BaseModel):
    contact_id: int
    outcome: str = Field(pattern="^(answered|no_answer|busy|invalid_number|voicemail|failed)$")
    attempted_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)

class LocationUpdate(BaseModel):
    status: str = Field(pattern="^(confirmed|unconfirmed|incorrect)$")
