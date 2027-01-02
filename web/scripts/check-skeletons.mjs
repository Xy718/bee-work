#!/usr/bin/env node
//Commit-Blocking Skeleton Screen & Scroll-Grid Hygiene Linter for bee-work Web
//
//Enforces:
//1. Shared Skeleton component (src/components/ui/skeleton/Skeleton.vue) carries aria-hidden="true".
//2. Zero raw text loading placeholders (e.g. "加载中...", "Loading...") in visible UI templates or DOM writes.
//3. Zero lone block-level spinning placeholders replacing layout skeletons.
//4. Conditional skeleton block containers carry aria-busy="true".
//5. Zero unlayered CSS position: relative on skeleton base selectors that would override Tailwind absolute/fixed utilities.
//6. Zero unconstrained vertical-scroll CSS Grid containers (grid + overflow-y-auto without grid-cols-*).

import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  buildLineStarts,
  indexToLineCol,
  lintSkeletonComponent,
  lintHtmlSkeletons,
  lintScriptSkeletons,
  lintCssSkeletons,
} from './skeleton-policy.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const webRoot = path.resolve(__dirname, '..')
const srcRoot = path.join(webRoot, 'src')
const skeletonCompPath = path.join(srcRoot, 'components', 'ui', 'skeleton', 'Skeleton.vue')

function walkFiles(dir, acc = []) {
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, ent.name)
    if (ent.isDirectory()) {
      walkFiles(full, acc)
    } else {
      acc.push(full)
    }
  }
  return acc
}

function offsetIssues(issues, baseLine) {
  return issues.map((iss) => ({
    ...iss,
    line: baseLine + iss.line - 1,
  }))
}

const allIssues = []
let scannedFiles = 0

if (!fs.existsSync(skeletonCompPath)) {
  allIssues.push({
    file: 'src/components/ui/skeleton/Skeleton.vue',
    line: 1,
    col: 1,
    rule: 'skeleton-component-missing',
    message: '缺少全局共享Skeleton基础组件 src/components/ui/skeleton/Skeleton.vue',
  })
}

for (const file of walkFiles(srcRoot)) {
  if (/\.(?:spec|test)\.[jt]sx?$/.test(file)) continue
  if (!/\.(?:vue|ts|tsx|js|jsx|mjs|css)$/.test(file)) continue
  scannedFiles++

  const rel = path.relative(webRoot, file).split(path.sep).join('/')
  const src = fs.readFileSync(file, 'utf8')
  const lineStarts = buildLineStarts(src)

  if (file === skeletonCompPath) {
    allIssues.push(...lintSkeletonComponent(src, rel))
  }

  if (file.endsWith('.vue')) {
    const tplOpen = /<template\b[^>]*>/i.exec(src)
    const tplCloseIdx = src.lastIndexOf('</template>')
    if (tplOpen && tplCloseIdx > tplOpen.index) {
      const contentStart = tplOpen.index + tplOpen[0].length
      const baseLine = indexToLineCol(lineStarts, contentStart).line
      const tplBody = src.slice(contentStart, tplCloseIdx)
      allIssues.push(...offsetIssues(lintHtmlSkeletons(tplBody, rel), baseLine))
    }

    const scriptRe = /<script\b[^>]*>([\s\S]*?)<\/script>/gi
    let sm
    while ((sm = scriptRe.exec(src)) !== null) {
      const openTagEnd = sm.index + sm[0].indexOf('>') + 1
      const baseLine = indexToLineCol(lineStarts, openTagEnd).line
      allIssues.push(...offsetIssues(lintScriptSkeletons(sm[1], rel), baseLine))
    }

    const styleRe = /<style\b[^>]*>([\s\S]*?)<\/style>/gi
    let stm
    while ((stm = styleRe.exec(src)) !== null) {
      const openTagEnd = stm.index + stm[0].indexOf('>') + 1
      const baseLine = indexToLineCol(lineStarts, openTagEnd).line
      allIssues.push(...offsetIssues(lintCssSkeletons(stm[1], rel), baseLine))
    }
  } else if (file.endsWith('.css')) {
    allIssues.push(...lintCssSkeletons(src, rel))
  } else {
    allIssues.push(...lintScriptSkeletons(src, rel))
  }
}

if (allIssues.length > 0) {
  console.error(`[skeleton-lint] FAILED with ${allIssues.length} violation(s):`)
  for (const iss of allIssues) {
    console.error(`  ${iss.file}:${iss.line}:${iss.col} [${iss.rule}] ${iss.message}`)
  }
  process.exit(1)
}

console.log(`[skeleton-lint] OK (${scannedFiles} source files verified, zero raw loading text, block spinners, unlayered position traps, or unconstrained scroll grids).`)
