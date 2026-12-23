import { ApiFailure } from './errors'
const media = new Set([
  'application/zip',
  'image/png',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
])
export async function readReport(response: Response): Promise<Blob> {
  const type = (response.headers.get('Content-Type') ?? '').split(';')[0]?.trim().toLowerCase()
  if (!type || !media.has(type)) {
    await response.body?.cancel().catch(() => undefined)
    throw new ApiFailure('protocol', 'invalid_response', response.status)
  }
  const buffer = await response.arrayBuffer()
  const blob = new Blob([buffer], { type })
  const length = response.headers.get('Content-Length')
  if (!blob.size || (length !== null && (!/^\d+$/.test(length) || Number(length) !== blob.size)))
    throw new ApiFailure('protocol', 'invalid_response', response.status)
  const prefix = new Uint8Array(buffer, 0, Math.min(buffer.byteLength, 8))
  const valid =
    type === 'image/png'
      ? [137, 80, 78, 71, 13, 10, 26, 10].every((byte, index) => prefix[index] === byte)
      : prefix[0] === 80 &&
        prefix[1] === 75 &&
        ((prefix[2] === 3 && prefix[3] === 4) || (prefix[2] === 5 && prefix[3] === 6))
  if (!valid) throw new ApiFailure('protocol', 'invalid_response', response.status)
  return blob
}
