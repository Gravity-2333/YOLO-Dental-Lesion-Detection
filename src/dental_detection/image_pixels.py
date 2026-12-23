"""Pixel conversion shared by upload normalization and direct image reads."""
from PIL import Image


def to_rgb8(image: Image.Image) -> Image.Image:
    if image.mode == "I;16":
        # Pillow clips 16-bit PNG samples above 255 on direct RGB conversion.
        # 65535 = 255 * 257. Round to the nearest level without stretching contrast.
        with image.point(lambda value: value / 257 + 0.5) as gray:
            return gray.convert("RGB")
    return image.convert("RGB")
