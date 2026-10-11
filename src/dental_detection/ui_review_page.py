from __future__ import annotations

from types import SimpleNamespace
import gradio as gr

from .result_levels import CLASS_DISPLAY_NAMES


def build_review_page() -> SimpleNamespace:
    with gr.Column(elem_classes=["review-workspace"]):
        with gr.Row(elem_classes=["review-heading"], equal_height=False):
            gr.HTML('<header><span>IMAGE REVIEW</span><h2>结果复核</h2></header>', container=False)
            back = gr.Button("返回工作台", size="sm", elem_classes=["record-toolbar-button"])
        status = gr.HTML('<div class="review-empty">暂无活动检测结果</div>', container=False)
        with gr.Row(elem_classes=["review-layout"], equal_height=False):
            with gr.Column(scale=1, min_width=240, elem_classes=["review-controls"]):
                image_select = gr.Dropdown(label="当前影像", choices=[], interactive=False)
                # Let stale client values reach the identity checks during model/image switches.
                model_select = gr.Dropdown(label="复核模型", choices=[], interactive=False, allow_custom_value=True)
                box_select = gr.Dropdown(label="检测框", choices=[], interactive=False, allow_custom_value=True)
                category = gr.Dropdown(label="复核类别", choices=[(label, key) for key, label in CLASS_DISPLAY_NAMES.items()], interactive=False)
                included = gr.Checkbox(label="保留此检测框", value=True, interactive=False)
                apply = gr.Button("应用修改", variant="primary", interactive=False)
                confirm = gr.Button("确认该模型全部结果", interactive=False)
                restore = gr.Button("恢复该模型原始结果", interactive=False)
                feedback = gr.Textbox(value="", show_label=False, interactive=False, visible=False,
                                      lines=2, elem_classes=["review-feedback"])
            with gr.Column(scale=4, min_width=280, elem_classes=["review-viewer"]):
                caption = gr.HTML('<div class="review-image-title">复核影像</div>', container=False)
                image = gr.Image(label="复核影像", show_label=False, type="pil", interactive=False, buttons=["fullscreen"],
                                 height=480, elem_classes=["review-image"])
                details = gr.HTML('<div class="review-empty">暂无检测明细</div>', container=False)
        with gr.Accordion("复核修改记录", open=False):
            history = gr.HTML("暂无修改记录", container=False)
        token = gr.State("")
    return SimpleNamespace(**locals())
