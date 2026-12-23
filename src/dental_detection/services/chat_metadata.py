"""Optional title/followups cannot turn a successful reply into a failed reply."""
from ..chat_automation import generate_conversation_title, generate_followup_questions
from ..conversation_store import conversation_title


def generate_metadata(settings, snapshot, text):
    messages = [{"role": value["role"], "content": value["content"]}
        for value in snapshot["messages"] if value["role"] in {"user", "assistant"}]
    messages.append(dict(role="assistant", content=text))
    cancelled = snapshot.get("is_cancelled", lambda: snapshot["cancelled"])
    metadata = dict(followups=[], followup_action="send" if settings.followup_click_action == "直接发送" else "fill",
        automation_warnings=[])
    result = dict(metadata=metadata)
    if cancelled():
        return result
    if snapshot.get("automatic_title") and sum(value["role"] == "user" for value in messages) == 1:
        result["title"] = conversation_title(messages)
        if settings.title_generation_mode == "AI 自动生成":
            try:
                result["title"] = generate_conversation_title(settings, messages, request_retries=0)
            except Exception:
                metadata["automation_warnings"].append("title_failed")
    if not cancelled() and settings.followup_generation_enabled:
        try:
            metadata["followups"] = list(generate_followup_questions(settings, messages, request_retries=0))
        except Exception:
            metadata["automation_warnings"].append("followups_failed")
    return result
