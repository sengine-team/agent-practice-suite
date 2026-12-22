---
kind: feature
status: active
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [ui]
---

# Read the manual offline

Open the home page and skip to the main content.

## Sub-features

- `feat.open-local` (`human`, `llm` / `ui`)

## How to get to it

Open [the manual](../index.html) in a browser from a local checkout.
A file URL lets you read it without starting a web server.

## Driving it

1. With network access disabled, open the local home page.
2. Look for the Agent Practices Workshop heading and the styled practice directory.
3. Press Tab once to focus “Skip to content”, then Enter. The address ends in `#main`.

## Gotchas

Keep the directory structure when copying the manual. The stylesheet and tool pages use relative paths.
Source repository links lead to external sites.
