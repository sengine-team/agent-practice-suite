const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

async function browse(browser) {
  const page = await browser.newPage({ offline: true });
  const index = pathToFileURL(path.resolve("docs/index.html")).href;
  await page.goto(index);
  assert.equal(await page.locator("h1").innerText(), "Agent Practices");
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
    for (const heading of ["How it works", "Project inputs", "Try it"]) {
      assert.ok(await page.getByRole("heading", { name: heading, exact: true }).isVisible());
    }
    console.log("Read", title);
    await page.getByRole("link", { name: /Practice directory/ }).click();
    assert.equal(page.url(), index + "#directory");
  }
  console.log("Pass feat.browse-practices");

  await entries.first().click();
  await page.getByRole("link", { name: "Workflow", exact: true }).click();
  assert.equal(page.url(), index + "#workflow");
  assert.deepEqual(await page.locator("#workflow li strong").allTextContents(), [
    "Agree on recovery.", "Assign the work.", "Prove the change.", "Keep the evidence.",
  ]);
  assert.match(await page.locator("#workflow li").nth(2).innerText(), /observe whether the import resumes/);
  await page.getByRole("link", { name: /Back to top/ }).click();
  assert.equal(page.url(), index + "#main");
  console.log("Pass feat.trace-import");
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    await browse(browser);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
