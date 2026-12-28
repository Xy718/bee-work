/**
 * 提取跨平台路径末尾的关键层级（如 `.../bee-work/bridge`），避免长前缀截断后丢失真实项目目录名
 */
export function formatCompactPath(rawPath: string, tailSegments = 2): string {
  const trimmed = (rawPath || '').trim()
  if (!trimmed) return ''

  const isWin = trimmed.includes('\\') && !trimmed.includes('/')
  const sep = isWin ? '\\' : '/'
  const clean = trimmed.length > 1 ? trimmed.replace(/[\\/]+$/, '') : trimmed
  const parts = clean.split(/[\\/]+/).filter(Boolean)

  if (parts.length <= tailSegments) {
    return clean
  }
  return `…${sep}${parts.slice(-tailSegments).join(sep)}`
}
