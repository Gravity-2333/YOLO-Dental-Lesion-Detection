"""Generate plain-text replies from a frozen result context and admitted settings."""
from ..advice import detection_prompt
from ..ai_client import chat_completion
from ..ai_defaults import SAFETY_NOTICE
from .advice_engine import AdviceEngine
from .chat_metadata import generate_metadata


class ChatEngine(AdviceEngine):
    def generate(self, execution, snapshot):
        with self._lock:
            config = self._configs.get(execution["id"])
        if config is None:
            raise RuntimeError("Accepted chat configuration unavailable")
        if snapshot["cancelled"]:
            return dict(error_code="")
        if not config.ready:
            return dict(error_code="ai_unavailable")
        context = snapshot["context"]
        rows = [{key: row[key] for key in ("class", "confidence", "x1", "y1", "x2", "y2")}
            for row in context["detections"]]
        styles = {"简洁版": "简洁、重点明确。", "医生版": "专业克制，说明数据局限。", "患者版": "使用易懂中文，避免制造焦虑。"}
        instructions = (config.settings.custom_prompt + "\n" + styles.get(config.settings.advice_style, "")
            + "\n围绕本对话固定的检测结果版本回答；不要假设后续检查或修改已包含在上下文中。"
            + "人工修改后保留的是原模型分数，人工新增框没有模型分数。"
            + "结果状态：" + context["review_status"] + "。")
        # Do not send patient/file identifiers, image bytes, paths or payloads.
        messages = detection_prompt(rows, instructions)
        if context.get("advice"):
            messages.append(dict(role="assistant", content=context["advice"]["text"]))
        messages.extend({"role": value["role"], "content": value["content"]}
            for value in snapshot["messages"] if value["role"] in {"user", "assistant"})
        if sum(len(value["content"]) for value in messages) > 200000:
            return dict(error_code="ai_failed")
        try:
            text = str(chat_completion(config.settings, messages, temperature=0.2, max_tokens=1200, request_retries=0) or "").strip()
            if not text or len(text) > 19000:
                return dict(error_code="ai_failed")
            if SAFETY_NOTICE not in text:
                text += "\n\n" + SAFETY_NOTICE
            result = dict(text=text, error_code="")
            result.update(generate_metadata(config.settings, snapshot, text))
            return result
        except Exception:
            # Failures remain status, never fabricated assistant replies or raw errors.
            return dict(error_code="ai_failed")
