import { describe, expect, it } from 'vitest'
import { parseMarkdownSegments, toggleMarkdownCheckboxAt } from './markdown'

describe('parseMarkdownSegments', () => {
  it('extracts fenced code blocks with language and renders GFM tables', () => {
    const src = [
      'Here is the FOB calculation:',
      '',
      '```python',
      'def fob_price(unit_rmb: float) -> float:',
      '    return round(unit_rmb / 7.15, 2)',
      '```',
      '',
      '| Tier | Unit USD |',
      '| --- | --- |',
      '| 500 | 11.40 |',
    ].join('\n')

    const segs = parseMarkdownSegments(src)
    expect(segs).toHaveLength(3)
    expect(segs[0].kind).toBe('html')
    expect(segs[1]).toEqual({
      kind: 'code',
      lang: 'python',
      code: 'def fob_price(unit_rmb: float) -> float:\n    return round(unit_rmb / 7.15, 2)',
    })
    expect(segs[2].kind).toBe('html')
    if (segs[2].kind === 'html') {
      expect(segs[2].html).toContain('<table>')
      expect(segs[2].html).toContain('11.40')
    }
  })

  it('handles unclosed code fences during live streaming', () => {
    const streaming = 'Updating config:\n```ts\nconst mode = "acceptEdits"'
    const segs = parseMarkdownSegments(streaming)
    expect(segs).toHaveLength(2)
    expect(segs[1]).toEqual({
      kind: 'code',
      lang: 'ts',
      code: 'const mode = "acceptEdits"',
    })
  })

  it('neutralizes raw HTML XSS and javascript: links while keeping angle-bracket text readable', () => {
    const malicious =
      'Hello <script>alert(1)</script> <img src=x onerror=alert(2)> [click](javascript:alert(3)) **bold**'
    const segs = parseMarkdownSegments(malicious)
    expect(segs).toHaveLength(1)
    if (segs[0].kind === 'html') {
      expect(segs[0].html).not.toContain('<script>')
      expect(segs[0].html).not.toContain('<img')
      expect(segs[0].html).not.toContain('javascript:')
      expect(segs[0].html).toContain('&lt;script&gt;')
      expect(segs[0].html).toContain('<strong>bold</strong>')
    }
  })

  it('toggles interactive GFM task checkboxes outside fenced code blocks', () => {
    const md = [
      '- [ ] Verify buyer domain',
      '```md',
      '- [ ] Ignored inside fence',
      '```',
      '- [x] Calculate FOB tiers',
    ].join('\n')

    const segs = parseMarkdownSegments(md, { interactiveCheckboxes: true })
    const htmlSegs = segs.filter((s) => s.kind === 'html')
    expect(htmlSegs[0].kind === 'html' && htmlSegs[0].html).toContain('data-task-idx="0"')
    expect(htmlSegs[1].kind === 'html' && htmlSegs[1].html).toContain('data-task-idx="1"')

    const toggled0 = toggleMarkdownCheckboxAt(md, 0)
    expect(toggled0).toContain('- [x] Verify buyer domain')
    expect(toggled0).toContain('- [ ] Ignored inside fence')

    const toggled1 = toggleMarkdownCheckboxAt(toggled0, 1)
    expect(toggled1).toContain('- [ ] Calculate FOB tiers')
  })
})
