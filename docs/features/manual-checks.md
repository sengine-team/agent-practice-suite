---
kind: feature
status: active
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [cli]
---

# Check manual HTML and links

Run the contributor checks from a checkout.

## Sub-features

- `feat.validate-manual` (`human`, `llm` / `cli`)

## How to get to it

From the repository root, run `just check`.
The [setup instructions](../../README.md#check-a-change) list the required tools.

## Driving it

1. Run the recipe with Node.js 24.8 or later, npm, just and lychee 0.24.2 available.
2. HTML Validate checks every manual HTML page. If it succeeds, lychee checks the README and manual HTML for local files and fragment targets.
3. Expect exit zero and zero link errors. If a check fails, read its file or link diagnostic before running the recipe again.

## Gotchas

The first command may need network access to fetch HTML Validate 11.28.0 through npx.
Lychee runs offline and skips external URLs.
