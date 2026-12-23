import { ReviewEditError, type ImageSize, type Rectangle } from './types'

export type Point = Readonly<{ x: number; y: number }>
export type Viewport = Readonly<{ scale: number; offsetX: number; offsetY: number }>
const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(value, high))
function finite(...values: number[]) {
  if (!values.every(Number.isFinite)) throw new ReviewEditError('invalid_geometry')
}
function size(value: ImageSize) {
  finite(value.width, value.height)
  if (value.width <= 0 || value.height <= 0) throw new ReviewEditError('invalid_geometry')
}
function view(value: Viewport) {
  finite(value.scale, value.offsetX, value.offsetY)
  if (value.scale <= 0) throw new ReviewEditError('invalid_geometry')
}
function point(x: number, y: number): Point {
  finite(x, y)
  return { x, y }
}
export function fitViewport(image: ImageSize, container: ImageSize): Viewport {
  size(image)
  size(container)
  const scale = Math.min(container.width / image.width, container.height / image.height)
  const result = {
    scale,
    offsetX: (container.width - image.width * scale) / 2,
    offsetY: (container.height - image.height * scale) / 2,
  }
  view(result)
  return result
}
export function toDisplay(position: Point, viewport: Viewport): Point {
  view(viewport)
  finite(position.x, position.y)
  return point(
    position.x * viewport.scale + viewport.offsetX,
    position.y * viewport.scale + viewport.offsetY,
  )
}
export function toImage(position: Point, viewport: Viewport): Point {
  view(viewport)
  finite(position.x, position.y)
  return point(
    (position.x - viewport.offsetX) / viewport.scale,
    (position.y - viewport.offsetY) / viewport.scale,
  )
}
export function localPoint(client: Point, origin: Readonly<{ left: number; top: number }>): Point {
  finite(client.x, client.y, origin.left, origin.top)
  return point(client.x - origin.left, client.y - origin.top)
}
export function panViewport(viewport: Viewport, delta: Point): Viewport {
  view(viewport)
  finite(delta.x, delta.y)
  const result = {
    ...viewport,
    offsetX: viewport.offsetX + delta.x,
    offsetY: viewport.offsetY + delta.y,
  }
  view(result)
  return result
}
export function zoomAt(viewport: Viewport, nextScale: number, anchor: Point): Viewport {
  const pinned = toImage(anchor, viewport)
  const result = {
    scale: nextScale,
    offsetX: anchor.x - pinned.x * nextScale,
    offsetY: anchor.y - pinned.y * nextScale,
  }
  view(result)
  return result
}
export function validRectangle(
  rectangle: Readonly<Rectangle>,
  image: ImageSize,
  minimum = 0,
): void {
  size(image)
  finite(rectangle.x1, rectangle.y1, rectangle.x2, rectangle.y2, minimum)
  if (
    minimum < 0 ||
    rectangle.x1 < 0 ||
    rectangle.y1 < 0 ||
    rectangle.x2 > image.width ||
    rectangle.y2 > image.height ||
    rectangle.x2 <= rectangle.x1 ||
    rectangle.y2 <= rectangle.y1 ||
    rectangle.x2 - rectangle.x1 < minimum ||
    rectangle.y2 - rectangle.y1 < minimum
  )
    throw new ReviewEditError('invalid_geometry')
}
export function clipRectangle(
  rectangle: Readonly<Rectangle>,
  image: ImageSize,
  minimum = 2,
): Rectangle {
  size(image)
  finite(rectangle.x1, rectangle.y1, rectangle.x2, rectangle.y2)
  if (rectangle.x2 <= rectangle.x1 || rectangle.y2 <= rectangle.y1)
    throw new ReviewEditError('invalid_geometry')
  const result = {
    x1: clamp(rectangle.x1, 0, image.width),
    y1: clamp(rectangle.y1, 0, image.height),
    x2: clamp(rectangle.x2, 0, image.width),
    y2: clamp(rectangle.y2, 0, image.height),
  }
  validRectangle(result, image, minimum)
  return result
}
export function rectangleFromPoints(start: Point, end: Point, image: ImageSize): Rectangle {
  finite(start.x, start.y, end.x, end.y)
  return clipRectangle(
    {
      x1: Math.min(start.x, end.x),
      y1: Math.min(start.y, end.y),
      x2: Math.max(start.x, end.x),
      y2: Math.max(start.y, end.y),
    },
    image,
  )
}
export function moveRectangle(
  rectangle: Readonly<Rectangle>,
  delta: Point,
  image: ImageSize,
): Rectangle {
  validRectangle(rectangle, image)
  finite(delta.x, delta.y)
  const width = rectangle.x2 - rectangle.x1,
    height = rectangle.y2 - rectangle.y1
  const x1 = clamp(rectangle.x1 + delta.x, 0, image.width - width)
  const y1 = clamp(rectangle.y1 + delta.y, 0, image.height - height)
  const result = { x1, y1, x2: x1 + width, y2: y1 + height }
  validRectangle(result, image)
  return result
}
export function transformedRectangle(
  node: Readonly<{
    x: number
    y: number
    width: number
    height: number
    scaleX: number
    scaleY: number
    rotation: number
  }>,
  image: ImageSize,
): Rectangle {
  finite(node.x, node.y, node.width, node.height, node.scaleX, node.scaleY, node.rotation)
  if (
    node.width <= 0 ||
    node.height <= 0 ||
    node.scaleX <= 0 ||
    node.scaleY <= 0 ||
    node.rotation !== 0
  )
    throw new ReviewEditError('invalid_geometry')
  return clipRectangle(
    {
      x1: node.x,
      y1: node.y,
      x2: node.x + node.width * node.scaleX,
      y2: node.y + node.height * node.scaleY,
    },
    image,
  )
}
