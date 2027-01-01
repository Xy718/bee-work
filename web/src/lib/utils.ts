import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function shortSessionId(sid: string | null | undefined, len = 6): string {
  if (!sid) return ''
  const clean = sid.trim()
  return clean.length <= len ? clean : clean.slice(-len)
}
