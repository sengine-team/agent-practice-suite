const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

async function browse(browser) {
  const page = await browser.newPage({ offline: true });
  const index = pathToFileURL(path.resolve("docs/index.html")).href;
  await page.goto(index);
  assert.equal(await page.locator("h1").innerText(), "Agent Practices Workshop");
  assert.ok(await page.locator("link[rel=stylesheet]").evaluate(link => link.sheet?.href.endsWith("/style.css")));
  await page.keyboard.press("Tab");
  assert.equal(await page.locator(":focus").innerText(), "Skip to content");
  await page.keyboard.press("Enter");
  assert.equal(page.url(), index + "#main");
  assert.ok(await page.locator("link[rel=stylesheet]").evaluate(link => link.sheet && [...document.styleSheets].includes(link.sheet)));
  console.log("Pass feat.open-local");

  await page.getByRole("link", { name: /Explore the directory/ }).click();
  assert.equal(page.url(), index + "#directory");
  const entries = page.locator("#directory li a");
  assert.equal(await entries.count(), 12);
  for (const entry of await entries.all()) {
    const title = (await entry.locator("strong").innerText()).replace("↗", "").trim();
    await entry.click();
    assert.equal(await page.locator("h1").innerText(), title);
    for (const heading of ["How it works", "Project inputs", "Try it", "Apply it to a repository", "Standalone and with Ops", "What ships"]) {
      assert.ok(await page.getByRole("heading", { name: heading, exact: true }).isVisible());
    }
    console.log("Read", title);
    await page.getByRole("link", { name: /Practice directory/ }).click();
    assert.equal(page.url(), index + "#directory");
  }
  console.log("Pass feat.browse-practices");

  await entries.first().click();
  await page.getByRole("link", { name: "Import example", exact: true }).click();
  assert.equal(page.url(), index + "#workflow");
  assert.deepEqual(await page.locator("#workflow li strong").allTextContents(), [
    "Agree on recovery.", "Assign the work.", "Prove the change.", "Keep the evidence.",
  ]);
  assert.match(await page.locator("#workflow li").nth(2).innerText(), /observe whether the import resumes/);
  await page.getByRole("link", { name: /Back to top/ }).click();
  assert.equal(page.url(), index + "#main");
  console.log("Pass feat.trace-import");
}

async function checkAllLinks(browser) {
  const context = await browser.newContext({ offline: true });
  try {
    const page = await context.newPage();
    const target = await context.newPage();
    const root = path.resolve("docs");
    const guideNames = ["install", "apply-to-repo", "standalone-vs-ops", "ops-and-garden", "workflows"];
    const guides = guideNames.map(name => `guides/${name}.html`);
    const files = fs.readdirSync(root, { recursive: true }).filter(file => file.endsWith(".html"));
    const expectedPages = [
      "guides/apply-to-repo.html",
      "guides/install.html",
      "guides/ops-and-garden.html",
      "guides/standalone-vs-ops.html",
      "guides/workflows.html",
      "index.html",
      "tools/architecture.html",
      "tools/building.html",
      "tools/builds.html",
      "tools/diagramming.html",
      "tools/docs.html",
      "tools/intake.html",
      "tools/ops.html",
      "tools/quota-select.html",
      "tools/research.html",
      "tools/shared-knowledge.html",
      "tools/sprawl.html",
      "tools/writing-code.html",
    ];
    assert.deepEqual(files.sort(), expectedPages, "manual pages");
    const index = pathToFileURL(path.join(root, "index.html"));
    const guideURLs = guides.map(file => new URL(file, index).href);
    let links = 0;
    let sources = 0;
    for (const file of files.sort()) {
      await page.goto(pathToFileURL(path.join(root, file)).href);
      assert.ok(await page.locator("h1").isVisible(), file);
      assert.ok(await page.locator("link[rel=stylesheet]").evaluate(link => link.sheet?.href.endsWith("/style.css") && getComputedStyle(document.body).marginTop === "0px"), file);
      const nav = await page.locator("nav a").evaluateAll(items => items.map(item => item.href));
      for (const url of guideURLs) assert.ok(nav.includes(url), `${file}: navigation missing ${url}`);
      if (file === "index.html") {
        assert.deepEqual(await page.locator("#guides a").evaluateAll(items => items.map(item => item.href)), guideURLs);
      }
      const hrefs = await page.locator("a[href]").evaluateAll(items => items.map(item => item.href));
      const external = hrefs.filter(href => new URL(href).protocol !== "file:");
      const expected = file.startsWith("tools/") ? [`https://github.com/sengine-team/agent-practice-${path.basename(file, ".html")}`] : [];
      assert.deepEqual(external, expected, file);
      sources += external.length;
      for (const href of hrefs) {
        const url = new URL(href);
        if (url.protocol !== "file:") continue;
        await target.goto(href);
        assert.ok(await target.locator("main").isVisible(), `${file}: ${href}`);
        if (url.hash) {
          assert.ok(await target.evaluate(id => Boolean(document.getElementById(id)), decodeURIComponent(url.hash.slice(1))), href);
        }
        links++;
      }
    }
    await page.goto(index.href);
    for (const guide of guides) {
      const entry = page.locator(`#guides a[href="${guide}"]`);
      const title = await entry.innerText();
      await entry.click();
      assert.equal(page.url(), new URL(guide, index).href);
      assert.equal(await page.locator("h1").innerText(), title);
      await page.getByRole("link", { name: /Practice directory/ }).click();
    }
    console.log("Pass feat.read-guides", guides.length, "guides");
    console.log("Pass feat.follow-manual-links", files.length, "pages,", links, "local links,", sources, "source addresses");
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    await browse(browser);
    await checkAllLinks(browser);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
