from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None
    request_id: str | None = Field(default=None)


class ErrorResponse(BaseModel):
    error: ErrorDetail
