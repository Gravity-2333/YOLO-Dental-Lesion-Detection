"""Browser-editable detection/viewing defaults; paths and secrets are excluded."""
from pydantic import Field, StrictBool, model_validator
from typing import Literal
from ..ai_defaults import DEFAULT_AI_PROMPT, DEFAULT_TITLE_GENERATION_PROMPT, DEFAULT_FOLLOWUP_GENERATION_PROMPT
from .common import Contract, ResourceId, UtcTime
from .detection import DeviceMode


class DetectionPreferences(Contract):
    model_ids: list[ResourceId] = Field(min_length=1, max_length=2)
    device: DeviceMode = "cpu"
    conf: float = Field(default=0.25, ge=0.01, le=0.99)
    iou: float = Field(default=0.7, ge=0.01, le=0.99)
    use_clahe: StrictBool = False
    auto_save: StrictBool = False

    @model_validator(mode="after")
    def unique_models(self):
        if len(set(self.model_ids)) != len(self.model_ids):
            raise ValueError("Duplicate preference model")
        return self


class ViewingPreferences(Contract):
    enable_compare: StrictBool = True
    magnifier_enabled: StrictBool = True
    show_summary: StrictBool = False


class AdvicePreferences(Contract):
    advice_style: Literal["简洁版", "医生版", "患者版"] = "简洁版"
    custom_prompt: str = Field(default=DEFAULT_AI_PROMPT, max_length=100000)


class ChatPreferences(Contract):
    title_generation_mode: Literal["本地规则", "AI 自动生成"] = "本地规则"
    title_generation_prompt: str = Field(default=DEFAULT_TITLE_GENERATION_PROMPT, max_length=100000)
    followup_generation_enabled: StrictBool = True
    followup_generation_prompt: str = Field(default=DEFAULT_FOLLOWUP_GENERATION_PROMPT, max_length=100000)
    followup_click_action: Literal["填入输入框", "直接发送"] = "填入输入框"
    task_temperature: float = Field(default=0.2, ge=0, le=2)
    task_max_tokens: int = Field(default=180, ge=32, le=800, strict=True)


class SettingsDetail(Contract):
    revision: int = Field(ge=0)
    updated_at: UtcTime | None = None
    detection: DetectionPreferences
    viewing: ViewingPreferences
    advice: AdvicePreferences
    chat: ChatPreferences


class SettingsUpdate(Contract):
    expected_revision: int = Field(ge=0)
    detection: DetectionPreferences
    viewing: ViewingPreferences
    advice: AdvicePreferences
    chat: ChatPreferences

    @model_validator(mode="after")
    def comparison_selection(self):
        if "enable_compare" not in self.viewing.model_fields_set:
            raise ValueError("Comparison preference must be explicit")
        if not self.viewing.enable_compare and len(self.detection.model_ids) > 1:
            raise ValueError("Comparison disabled: select only the primary model")
        return self
