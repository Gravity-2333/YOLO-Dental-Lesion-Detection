import { ApiFailure } from './errors'

const maximum = 64 * 1024 * 1024
export async function readImage(response: Response): Promise<Blob> {
  const mime = response.headers.get('Content-Type')?.split(';')[0]?.trim().toLowerCase()
  if (
    !mime ||
    !['image/png', 'image/jpeg', 'image/webp', 'image/bmp'].includes(mime) ||
    !response.body
  ) {
    await response.body?.cancel().catch(() => undefined)
    throw new ApiFailure('protocol', 'invalid_image_response')
  }
  const size = response.headers.get('Content-Length')
  if (size && (!/^\d+$/.test(size) || Number(size) > maximum)) {
    await response.body.cancel().catch(() => undefined)
    throw new ApiFailure('protocol', 'invalid_image_response')
  }
  const reader = response.body.getReader()
  const parts: BlobPart[] = []
  let total = 0
  let complete = false
  try {
    while (true) {
      const next = await reader.read()
      if (next.done) {
        complete = true
        break
      }
      total += next.value.byteLength
      if (total > maximum) throw new ApiFailure('protocol', 'image_response_too_large')
      parts.push(new Uint8Array(next.value))
    }
    if (!total) throw new ApiFailure('protocol', 'invalid_image_response')
    return new Blob(parts, { type: mime })
  } finally {
    if (!complete) await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}
