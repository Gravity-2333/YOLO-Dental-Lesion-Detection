from __future__ import annotations

from types import ModuleType, SimpleNamespace


def bind_review_events(c: SimpleNamespace, h: ModuleType) -> None:
    r = c.review
    inputs = [c.batch_state, c.batch_select, r.model_select, r.box_select, c.patient_select]
    outputs = [r.status, r.image_select, r.model_select, r.box_select, r.category, r.included,
               r.image, r.details, r.history, r.token, r.apply, r.confirm, r.restore, r.caption]
    h.gr.on(triggers=[c.batch_state.change, c.batch_select.change, c.patient_select.change,
                      c.review_tab.select, r.model_select.input, r.box_select.input],
            fn=h.refresh_review_page, inputs=inputs, outputs=outputs,
            concurrency_id=h.RESULT_VIEW_CONCURRENCY_ID, concurrency_limit=1,
            trigger_mode="always_last", show_progress="hidden")
    h.gr.on(triggers=[c.review_tab.select, c.patient_select.change, c.batch_select.input,
                      r.image_select.input, r.model_select.input, r.box_select.input,
                      c.image.input, c.batch_files.upload, c.clear_session_btn.click],
            fn=lambda: h.gr.update(value="", visible=False), outputs=r.feedback, queue=False, show_progress="hidden")
    selection_event = r.image_select.input(fn=h.select_review_image, inputs=[r.image_select, c.batch_state, c.show_summary],
                                          outputs=c.common_outputs, concurrency_id=h.RESULT_VIEW_CONCURRENCY_ID,
                                          concurrency_limit=1, trigger_mode="always_last", show_progress="hidden")
    selection_event.success(fn=lambda: h.clear_review_conversation("", len(c.chat_suggestion_buttons)),
                            outputs=[c.current_conversation_file_state, c.conversation_title_input, c.chat_input, *c.chat_suggestion_buttons],
                            show_progress="hidden")
    r.back.click(fn=lambda: h.gr.update(selected="workbench"), outputs=c.main_tabs, show_progress="hidden")
    action_inputs = [*inputs, r.token, r.category, r.included, c.show_summary]
    events = []
    for button, handler in ((r.apply, h.edit_detection_review), (r.confirm, h.confirm_detection_review),
                            (r.restore, h.restore_detection_review)):
        event = button.click(fn=handler, inputs=action_inputs, outputs=[*c.common_outputs, r.feedback],
                             concurrency_id=h.RESULT_VIEW_CONCURRENCY_ID, concurrency_limit=1, show_progress="minimal")
        events.append(event)
        event.success(fn=lambda feedback: h.clear_review_conversation(feedback, len(c.chat_suggestion_buttons)), inputs=r.feedback,
                      outputs=[c.current_conversation_file_state, c.conversation_title_input, c.chat_input, *c.chat_suggestion_buttons],
                      show_progress="hidden")
    h.gr.on(triggers=[c.image.input, c.batch_select.input, c.patient_select.input,
                      c.case_patient_select.input, c.history_patient_select.input, c.clear_session_btn.click,
                      c.batch_files.upload, r.model_select.input, r.image_select.input],
            fn=None, cancels=events, queue=False, show_progress="hidden")
