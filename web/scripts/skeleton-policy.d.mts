export interface SkeletonPolicyIssue {
  file: string
  line: number
  col: number
  rule: string
  message: string
}

export function buildLineStarts(text: string): number[]
export function indexToLineCol(
  lineStarts: number[],
  index: number
): { line: number; col: number }
export function isRawLoadingPlaceholderText(raw: string): boolean
export function lintSkeletonComponent(
  source: string,
  file: string
): SkeletonPolicyIssue[]
export function lintHtmlSkeletons(
  source: string,
  file: string
): SkeletonPolicyIssue[]
export function lintScriptSkeletons(
  source: string,
  file: string,
  options?: { allowLocaleFiles?: boolean; allowFiles?: Set<string> }
): SkeletonPolicyIssue[]
export function lintCssSkeletons(
  source: string,
  file: string
): SkeletonPolicyIssue[]
