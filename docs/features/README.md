---
kind: process
status: active
last_verified: 2026-12-11
---

# Suite manual features

| Feature | What you can do | Actors | Surfaces |
| --- | --- | --- | --- |
| [Offline manual](offline-manual.md) | Open the styled manual from disk and skip to its content. | human, llm | ui |
| [Practice directory](practice-directory.md) | Find a practice, read its example and return to the directory. | human, llm | ui |
| [Integration walkthrough](integration-walkthrough.md) | Trace an interrupted import from request to verification. | human, llm | ui |
| [Developer guides](developer-guides.md) | Choose a guide and follow its project or source links. | human, llm | ui |
| [Manual checks](manual-checks.md) | Validate the HTML and check local links and fragments. | human, llm | cli |

## Coverage

The local manual and its contributor checks have complete coverage.

Agents can follow the same links through a browser driver.

The twelve linked projects provide their own tools.

GitHub Pages publication requires a successful default-branch workflow and remains Unrun (destructive/external side-effect). The [repository README](../../README.md) describes deployment.
