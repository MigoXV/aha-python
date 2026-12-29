"""转写适配器发现接口的响应契约。"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializeAsAny, model_validator


class AdapterConfig(BaseModel):
    """转写适配器配置的基类，保留 SDK 尚未识别的字段。"""

    model_config = ConfigDict(extra="allow")


class PromptTuningConfig(AdapterConfig):
    num_virtual_tokens: int = Field(gt=0)


_CONFIG_BY_TYPE: dict[str, type[AdapterConfig]] = {
    "prompt_tuning": PromptTuningConfig,
}


class TranscriptionAdapter(BaseModel):
    id: str = Field(min_length=1)
    object: Literal["adapter"]
    type: str = Field(min_length=1)
    model: str = Field(min_length=1)
    description: str | None = None
    details: str | None = None
    config: SerializeAsAny[AdapterConfig] | None = None

    @model_validator(mode="before")
    @classmethod
    def _parse_config(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        adapter_type = value.get("type")
        if not isinstance(adapter_type, str):
            return value
        config_model = _CONFIG_BY_TYPE.get(adapter_type)
        config = value.get("config")
        if config_model is None and config is None:
            return value
        return {**value, "config": (config_model or AdapterConfig).model_validate(config)}


class TranscriptionAdapterList(BaseModel):
    object: Literal["list"]
    data: list[TranscriptionAdapter]
