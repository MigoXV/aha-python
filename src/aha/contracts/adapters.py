"""转写适配器发现接口的响应契约。"""

from typing import Literal

from pydantic import BaseModel, Field


class TranscriptionAdapter(BaseModel):
    id: str = Field(min_length=1)
    object: Literal["adapter"]
    type: str = Field(min_length=1)
    model: str = Field(min_length=1)
    num_virtual_tokens: int | None = Field(default=None, gt=0)


class TranscriptionAdapterList(BaseModel):
    object: Literal["list"]
    data: list[TranscriptionAdapter]
