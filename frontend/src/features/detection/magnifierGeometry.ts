export interface ImageFrame {
  left: number
  top: number
  width: number
  height: number
  naturalWidth: number
  naturalHeight: number
}

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(value, high))

export function magnifierSample(
  frame: ImageFrame,
  point: { x: number; y: number },
  viewport: { width: number; height: number },
  zoom: number,
) {
  if (
    ![...Object.values(frame), point.x, point.y, viewport.width, viewport.height, zoom].every(
      Number.isFinite,
    ) ||
    frame.width <= 0 ||
    frame.height <= 0 ||
    frame.naturalWidth <= 0 ||
    frame.naturalHeight <= 0 ||
    viewport.width <= 20 ||
    viewport.height <= 20 ||
    zoom < 1.5 ||
    zoom > 5
  )
    return null
  const scale = Math.min(frame.width / frame.naturalWidth, frame.height / frame.naturalHeight)
  const contentWidth = frame.naturalWidth * scale
  const contentHeight = frame.naturalHeight * scale
  const x = point.x - frame.left - (frame.width - contentWidth) / 2
  const y = point.y - frame.top - (frame.height - contentHeight) / 2
  if (x < 0 || y < 0 || x > contentWidth || y > contentHeight) return null
  const width = Math.min(224, viewport.width - 16)
  const height = Math.min(144, viewport.height - 16)
  const drawWidth = width - 4
  const drawHeight = height - 4
  const sourceWidth = Math.min(frame.naturalWidth, drawWidth / zoom / scale)
  const sourceHeight = Math.min(frame.naturalHeight, drawHeight / zoom / scale)
  return {
    left: clamp(
      point.x + (x <= contentWidth / 2 ? -width - 18 : 18),
      8,
      viewport.width - width - 8,
    ),
    top: clamp(
      point.y + (y <= contentHeight / 2 ? -height - 18 : 18),
      8,
      viewport.height - height - 8,
    ),
    width,
    height,
    drawWidth,
    drawHeight,
    sourceWidth,
    sourceHeight,
    sourceX: clamp(x / scale - sourceWidth / 2, 0, frame.naturalWidth - sourceWidth),
    sourceY: clamp(y / scale - sourceHeight / 2, 0, frame.naturalHeight - sourceHeight),
  }
}
