"""Ordinary backup preferences; safe to import in a read-only host CLI."""

PREFERENCE_TYPES = {
    "custom_prompt": str, "advice_style": str, "title_generation_mode": str, "title_generation_prompt": str,
    "followup_generation_enabled": bool, "followup_generation_prompt": str, "followup_click_action": str,
    "task_temperature": float, "task_max_tokens": int, "model_mode": str, "enable_compare": bool,
    "show_summary": bool, "magnifier_enabled": bool, "auto_save": bool, "save_history": bool, "history_limit": int,
}
PREFERENCE_FIELDS = tuple(PREFERENCE_TYPES)
# save_history/history_limit remain backup compatibility values only. New API
# task history is always persisted and never pruned by these legacy settings.


def validated_preferences(values):
    if not isinstance(values, dict) or set(values) - set(PREFERENCE_TYPES):
        raise ValueError("备份设置包含不允许恢复的字段。")
    result = {}
    for key, value in values.items():
        expected = PREFERENCE_TYPES[key]
        valid = type(value) in {int, float} and 0 <= value <= 2 if expected is float else type(value) is expected
        if not valid or isinstance(value, str) and len(value) > 100000:
            raise ValueError("备份中的普通设置类型或内容无效。")
        result[key] = value
    if not 1 <= result.get("history_limit", 100) <= 1000 or not 32 <= result.get("task_max_tokens", 180) <= 800:
        raise ValueError("备份中的记录或输出限制无效。")
    choices = {"advice_style": {"简洁版", "医生版", "患者版"},
               "title_generation_mode": {"本地规则", "AI 自动生成"},
               "followup_click_action": {"填入输入框", "直接发送"}, "model_mode": {"单模型", "对比模型"}}
    if any(key in result and result[key] not in options for key, options in choices.items()):
        raise ValueError("备份中的普通设置选项不受支持。")
    return result
