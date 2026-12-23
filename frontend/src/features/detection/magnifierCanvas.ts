import type { magnifierSample } from './magnifierGeometry'

// Canvas is an isolated drawing boundary; geometry remains independent of the DOM.
export function paintMagnifier(
  target: HTMLCanvasElement,
  source: HTMLImageElement,
  area: NonNullable<ReturnType<typeof magnifierSample>>,
  pixelRatio: number,
): boolean {
  const context = target.getContext('2d')
  if (!context) return false
  target.width = Math.round(area.drawWidth * pixelRatio)
  target.height = Math.round(area.drawHeight * pixelRatio)
  context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0)
  context.imageSmoothingEnabled = true
  context.imageSmoothingQuality = 'high'
  context.clearRect(0, 0, area.drawWidth, area.drawHeight)
  context.drawImage(
    source,
    area.sourceX,
    area.sourceY,
    area.sourceWidth,
    area.sourceHeight,
    0,
    0,
    area.drawWidth,
    area.drawHeight,
  )
  return true
}
