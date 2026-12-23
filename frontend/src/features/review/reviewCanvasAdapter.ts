import type { Rect } from 'konva/lib/shapes/Rect'
import type { TransformerConfig } from 'konva/lib/shapes/Transformer'
import { moveRectangle, transformedRectangle } from './geometry'
import type { FrozenBox, ImageSize, Rectangle } from './types'

export function transformerConfiguration(scale: number): TransformerConfig {
  return {
    rotateEnabled: false,
    flipEnabled: false,
    keepRatio: false,
    ignoreStroke: true,
    preventDefault: false,
    boundBoxFunc: (oldBox, newBox) =>
      newBox.width >= 2 * scale && newBox.height >= 2 * scale ? newBox : oldBox,
  }
}

export function rectangleAttributes(rectangle: Readonly<Rectangle>) {
  return {
    x: rectangle.x1,
    y: rectangle.y1,
    width: rectangle.x2 - rectangle.x1,
    height: rectangle.y2 - rectangle.y1,
    scaleX: 1,
    scaleY: 1,
    rotation: 0,
  }
}

export function resetRectangle(node: Rect, box: FrozenBox) {
  node.setAttrs(rectangleAttributes(box.rectangle))
}

export function readRectangle(node: Rect, box: FrozenBox, image: ImageSize, resize: boolean) {
  return resize
    ? transformedRectangle(
        {
          x: node.x(),
          y: node.y(),
          width: node.width(),
          height: node.height(),
          scaleX: node.scaleX(),
          scaleY: node.scaleY(),
          rotation: node.rotation(),
        },
        image,
      )
    : moveRectangle(
        box.rectangle,
        {
          x: node.x() - box.rectangle.x1,
          y: node.y() - box.rectangle.y1,
        },
        image,
      )
}
