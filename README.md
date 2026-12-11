# Agent Practices Suite

The [suite manual](docs/index.html) explains how twelve Agent Practices projects fit together. Choose a practice in the directory to find its purpose, project inputs and a first example. The [workflow guide](docs/index.html#workflow) follows an interrupted file import from request to verification.

## Read the manual locally

Open `docs/index.html` in a browser. The pages and stylesheet use relative links and work offline. Source repository links may require access.

## Check a change

Install Node.js 24.8 or later with npm, just and lychee 0.24.2. Run the checks from this checkout.

```sh
just check
```

The first check fetches HTML Validate through npm and validates every HTML page. The second checks local links and fragment identifiers in the manual and this README. It skips external URLs.

## Publish on GitHub Pages

Select **GitHub Actions** as the repository’s Pages source. The Pages workflow validates pull requests and pushes. A successful push to the default branch publishes the contents of `docs/`. You can also run the workflow manually on that branch.

See the [feature index](docs/features/README.md) for local browsing and verification steps.
