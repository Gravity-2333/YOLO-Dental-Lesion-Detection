from typing import Literal
from pydantic import Field
from .common import Contract, ResourceId
from .detection import DeviceMode
from .review import Category


class ModelInfo(Contract):
    model_id: ResourceId
    display_name: str
    architecture: str
    role: str
    weights_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    class_map: dict[str, Category]
    input_size: int = Field(gt=0)
    available: bool = Field(description="登记文件摘要及已配置的运行库预检身份匹配；读取目录时不执行试推理")
    unavailable_code: Literal["model_missing", "model_digest_mismatch", "model_unreadable", "model_runtime_mismatch"] | None = None


class ModelCatalog(Contract):
    items: list[ModelInfo]
    default_model_id: ResourceId | None
    device_options: list[DeviceMode] = Field(description="参数选项；CUDA实际可用性在任务受理时检查")
