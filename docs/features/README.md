---
kind: process
status: active
last_verified: 2026-12-12
---

# Suite manual features

| Feature | What you can do | Actors | Surfaces |
| --- | --- | --- | --- |
| [Offline manual](offline-manual.md) | Open the styled manual from disk and skip to its content. | human, llm | ui |
| [Practice directory](practice-directory.md) | Find a practice, read its example and return to the directory. | human, llm | ui |
| [Integration walkthrough](integration-walkthrough.md) | Trace an interrupted import from request to verification. | human, llm | ui |
| [Developer guides](developer-guides.md) | Choose a guide and follow its project or source links. | human, llm | ui |
| [Manual checks](manual-checks.md) | Validate the HTML and check local links and fragments. | human, llm | cli |
| [Install the suite](install-suite.md) | Choose a profile and install, plan, or uninstall the practices. | human, llm | cli |
| [Suite doctor](suite-doctor.md) | Check host registries, staged hashes, symlinks, live runtime links, and Antigravity bundles. | human, llm | cli |
| [Manual sync](manual-sync.md) | Compare practice pages with sibling skills, commands, and install flags. | human, llm | cli |

## Manual pages

The manual is 18 HTML pages: the [home page](../index.html), five guides, and twelve practice pages.

Guides: [Install the practices](../guides/install.html), [Adopt the suite in a repository](../guides/apply-to-repo.html), [Choose standalone or Ops](../guides/standalone-vs-ops.html), [Run Ops and Garden](../guides/ops-and-garden.html), and [Follow three developer workflows](../guides/workflows.html).

Practice pages: [Intake](../tools/intake.html), [Architecture](../tools/architecture.html), [Diagramming](../tools/diagramming.html), [Writing Code](../tools/writing-code.html), [Builds](../tools/builds.html), [Sprawl](../tools/sprawl.html), [Docs](../tools/docs.html), [Ops](../tools/ops.html), [Quota Select](../tools/quota-select.html), [Shared Knowledge](../tools/shared-knowledge.html), [Building](../tools/building.html), and [Research](../tools/research.html).

## What the checks cover

The browser checks local navigation and links. The contributor recipe validates HTML and fragments. Installer tests exercise selection, preflight, checkout, dry-run and uninstall behavior with stub repositories. `just test` also runs the doctor, clean, and manual-sync tests. `just clean` removes local caches and keeps tracked files.

Agents can follow the same links through a browser driver.

The twelve linked projects provide their own tools.

GitHub Pages publication requires a successful default-branch workflow and remains Unrun (destructive/external side-effect). The [repository README](../../README.md) describes deployment.
