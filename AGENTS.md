# bee-work Engineering & Agent Rules

## 1. Mandatory Bilingual Internationalization (Commit-Blocking)
- Every visible string in `web/src/` (labels, buttons, tooltips, placeholders, status badges, 3D labels, and error fallbacks) MUST be localized in BOTH `web/src/i18n/locales/zh-CN.ts` and `web/src/i18n/locales/en-US.ts` and referenced via `t('...')` or `$t('...')`.
- Never write hardcoded Chinese/CJK strings directly inside `.vue` templates or `.ts` string literals outside `web/src/i18n/`.
- `npm --prefix web run lint:i18n` (`node web/scripts/check-i18n.mjs`) is wired into `npm run build`, `.githooks/pre-commit`, and GitHub Actions CI. Any missing translation key, placeholder mismatch, untranslated `en-US` string, or hardcoded CJK UI text will fail the build and block `git commit`.

## 2. Visual & Copy Standards
- **Black-Gold Carbon Palette Only**: Keep the Division-inspired tactical palette (`#0a0a0b`, `zinc-*`, `amber-*`, `emerald-*`, `red-*`). Never introduce blue or purple UI accents.
- **Zero Middle-Dots**: Never use the middle-dot character (U+00B7) in UI text, locale files, documentation, or code comments. Use clean spacing, slashes (`/`), commas, parentheses, or independent badges instead.
- **Restrained Product Copy**: Avoid verbose decorative subtitles, repetitive instructional banners, or prompt-echoing jargon. Prefer real interactive state indicators and direct controls.
- **Zero-Shift Pixel-Locked Skeleton Screens (Commit-Blocking)**:
  - All async loading surfaces (auth bootstrap, lazy route-chunk fallbacks, lists/grids/KPI cards, bottom-anchored chat streams, right drawer tabs, and modal async lists) MUST reuse `web/src/components/ui/skeleton/Skeleton.vue` (`aria-hidden="true"` on primitives, `aria-busy="true"` on conditional skeleton containers, and `relative overflow-hidden` merged via `cn()` rather than unlayered CSS `position: relative` so `absolute`/`fixed` positioning stays intact).
  - Never render raw text loading placeholders (`Loading...`, `加载中...`) or lone block-level spinners in place of layout skeletons (only inline button submit spinners and streaming status indicators are exempt).
  - Measure real loaded DOM `getBoundingClientRect()` first and lock skeleton outer boxes, row heights, viewport row counts, and anchors to `<= 2px` delta: keep static chrome/titles/buttons visible in place, anchor auto-scrolled chat skeletons to the bottom (`justify-end`) with `[scrollbar-gutter:stable]`, and lock vertical-scroll CSS Grid containers with `grid-cols-[minmax(0,1fr)] overflow-x-hidden`.
  - Enforced by `npm --prefix web run lint:skeletons` (`web/scripts/check-skeletons.mjs` + `web/scripts/skeleton-policy.mjs`) in `npm run build`, `.githooks/pre-commit`, Docker gateway build, and GitHub Actions CI.

## 3. Public Repository Security
- `origin` (`https://github.com/Xy718/bee-work`) is a **PUBLIC** repository.
- Never commit real credentials, tokens, internal server IPs, private deployment domains, or personal host paths into tracked files, tests, screenshots, or commit messages. Use `deploy/.env.example` placeholders (`bee-work.example.com`, `/Users/your-user/workspace`).

## 4. Verification Commands
- Web i18n, skeleton lint, unit tests & type/bundle build: `cd web && npm run lint:i18n && npm run lint:skeletons && npm test && npm run build`
- Server unit tests: `cd server && uv run pytest -q`
- Bridge unit tests: `cd bridge && uv run pytest -q`
