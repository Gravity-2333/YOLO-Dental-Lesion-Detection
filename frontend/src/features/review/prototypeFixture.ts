import type { RawResult } from './types'

export function prototypeResult(): RawResult {
  return {
    task_id: 'prototype-task',
    image_id: 'prototype-image',
    model_id: 'prototype-model',
    raw_version: 'prototype-v1',
    width: 1600,
    height: 800,
    predictions: [
      {
        raw_box_id: 'top-left',
        category: 'Caries',
        confidence: 0.8,
        x1: 20,
        y1: 20,
        x2: 120,
        y2: 100,
      },
      {
        raw_box_id: 'top-right',
        category: 'Periapical_Lesion',
        confidence: 0.7,
        x1: 1480,
        y1: 20,
        x2: 1580,
        y2: 100,
      },
      {
        raw_box_id: 'bottom-left',
        category: 'Impacted',
        confidence: 0.6,
        x1: 20,
        y1: 700,
        x2: 120,
        y2: 780,
      },
      {
        raw_box_id: 'bottom-right',
        category: 'Caries',
        confidence: 0.9,
        x1: 1480,
        y1: 700,
        x2: 1580,
        y2: 780,
      },
    ],
  }
}

export async function prototypeImage() {
  const canvas = document.createElement('canvas')
  canvas.width = 1600
  canvas.height = 800
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('浏览器无法创建Canvas。')
  ctx.fillStyle = '#15202f'
  ctx.fillRect(0, 0, 1600, 800)
  ctx.strokeStyle = '#53647b'
  ctx.fillStyle = '#f0f4fc'
  ctx.font = '16px sans-serif'
  for (let x = 0; x < 1600; x += 100) {
    ctx.beginPath()
    ctx.moveTo(x, 0)
    ctx.lineTo(x, 800)
    ctx.stroke()
    ctx.fillText(String(x), x + 4, 18)
  }
  for (let y = 0; y < 800; y += 100) {
    ctx.beginPath()
    ctx.moveTo(0, y)
    ctx.lineTo(1600, y)
    ctx.stroke()
    ctx.fillText(String(y), 4, y + 36)
  }
  const image = new Image()
  image.src = canvas.toDataURL('image/png')
  await image.decode()
  return image
}
