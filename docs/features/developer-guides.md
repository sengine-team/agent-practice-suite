---
kind: feature
status: active
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [ui]
---

# Choose a developer guide

Use the home page or the main navigation to open any of the five guides.

## Sub-features

- `feat.read-guides` (`human`, `llm` / `ui`)
- `feat.follow-manual-links` (`human`, `llm` / `ui`)

## How to get to it

Open the Developer guides section on [the home page](../index.html). The five guides are [Install the practices](../guides/install.html), [Adopt the suite in a repository](../guides/apply-to-repo.html), [Choose standalone or Ops](../guides/standalone-vs-ops.html), [Run Ops and Garden](../guides/ops-and-garden.html), and [Follow three developer workflows](../guides/workflows.html).

## Driving it

1. Open a guide from the homepage and find its title in the main heading.
2. From a practice page, use the top navigation to reach the same guide.
3. Follow a practice link from the comparison table. Open its source link when you have network access.
4. From the repository root, run `node .agents/skills/verify-app/browse.cjs` with Node.js 24.8+, Playwright and compatible Chromium installed. The offline driver checks every page, local link and fragment. It checks each external source address against the expected repository name.

## Gotchas

Keep the guides and tools directories beside the homepage when copying the manual.
