export async function readAvailablePage<
  T extends { page: number; page_size: number; total: number },
>(
  requested: number,
  signal: AbortSignal,
  read: (page: number, signal: AbortSignal) => Promise<T>,
): Promise<T> {
  let page = requested
  let result: T
  do {
    signal.throwIfAborted()
    result = await read(page, signal)
    page = Math.max(1, Math.ceil(result.total / result.page_size))
  } while (result.page > page)
  return result
}
