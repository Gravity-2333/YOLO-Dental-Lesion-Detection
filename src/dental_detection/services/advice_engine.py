"""Version-bound local/optional AI advice; credentials never enter persisted jobs."""
from dataclasses import dataclass, field, replace
from threading import RLock

from ..advice import default_advice, detection_prompt
from ..ai_client import chat_completion, ai_advice_ready, resolve_api_key
from ..ai_defaults import SAFETY_NOTICE
from ..review_store import digest
from ..settings_store import AiSettings


@dataclass(frozen=True)
class AdviceConfig:
    settings: AiSettings = field(repr=False)
    ready: bool

    @property
    def public(self):
        return dict(model=self.settings.model, style=self.settings.advice_style,
                    prompt_sha256=digest(self.settings.custom_prompt), ai_ready=self.ready)


class AdviceEngine:
    def __init__(self, settings_provider):
        self.settings_provider = settings_provider
        self._configs = {}
        self._lock = RLock()

    def capture(self, mode):
        if mode == "local":
            return AdviceConfig(AiSettings(), False)
        settings = replace(self.settings_provider())
        ready = ai_advice_ready(settings)
        # Freeze the credential in private RAM, including environment-based keys.
        settings = replace(settings, api_key=resolve_api_key(settings), key_mode="直接 Key 值")
        return AdviceConfig(settings, ready)

    def register(self, advice_id, config):
        with self._lock:
            self._configs[advice_id] = config

    def discard(self, advice_id):
        with self._lock:
            self._configs.pop(advice_id, None)

    def clear(self):
        with self._lock:
            self._configs.clear()

    def generate(self, execution, snapshot):
        with self._lock:
            config = self._configs.get(execution["id"])
        if config is None:
            raise RuntimeError("Accepted advice configuration unavailable")
        rows = [{key: row[key] for key in ("class", "confidence", "x1", "y1", "x2", "y2")} for row in snapshot["detections"]]
        notice = ("结果状态：" + snapshot["review_status"] + "；结果来源：" + snapshot["target"]["source"]
                  + "。人工修改后保留的是原模型分数，人工新增框没有模型分数。")
        fallback = notice + "\n\n" + default_advice(rows)
        if execution["requested_mode"] == "local":
            return dict(text=fallback, provider="local", warning_code="")
        if not config.ready:
            return dict(text=fallback, provider="local", warning_code="ai_unavailable")
        try:
            # Only detection text and review status leave the host: no image,
            # patient/file identifiers, paths, snapshots or server credentials.
            style = {"简洁版": "简洁、重点明确。", "医生版": "专业克制，说明数据局限。", "患者版": "使用易懂中文，避免制造焦虑。"}.get(config.settings.advice_style, "")
            messages = detection_prompt(rows, config.settings.custom_prompt + "\n" + notice + "\n" + style)
            generated = str(chat_completion(config.settings, messages, temperature=0.2, max_tokens=700) or "").strip()
            if not generated or len(generated) > 20_000:
                raise ValueError("Invalid AI response")
            if SAFETY_NOTICE not in generated:
                generated += "\n\n" + SAFETY_NOTICE
            return dict(text=notice + "\n\n" + generated, provider="ai", warning_code="")
        except Exception:
            # Do not copy service error strings (or stale text) into a new result.
            return dict(text=fallback, provider="local", warning_code="ai_failed")
