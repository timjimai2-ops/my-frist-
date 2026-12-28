// Opt-in smoke test against the validated ten-year local research service.
// Pass an installed playwright-core module directory and a local Chrome executable.
const { chromium } = require(process.argv[2] || "playwright-core");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    executablePath: process.argv[3],
    headless: true,
    args: ["--disable-background-networking"],
  });
  try {
    const p = await browser.newPage({ viewport: { width: 1540, height: 1140 } });
    const errs = [];
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errs.push(e.message));
    await p.route("**/*", (r) =>
      ["localhost", "127.0.0.1"].includes(new URL(r.request().url()).hostname)
        ? r.continue()
        : r.abort(),
    );
    const url = "http://127.0.0.1:3000",
      wait = (ms) => p.waitForTimeout(ms),
      click = (name) => p.getByRole("button", { name, exact: true }).first().click();
    await p.goto(url + "/stocks?code=600519.SH");
    await p.locator(".kchart canvas").waitFor();
    await click("10年");
    await p.getByText(/2428 根/).waitFor();
    await click("周K");
    await p.getByText(/512 根/).waitFor();
    await click("月K");
    await p.getByText(/121 根/).waitFor();
    await click("扩大图表");
    await wait(550);
    const chart = p.locator(".kchart canvas").first();
    const b1 = await chart.boundingBox();
    const signature = () => chart.evaluate((el) => el.toDataURL().slice(-6000));
    await p.mouse.move(b1.x + b1.width * 0.5, b1.y + 120);
    await wait(380);
    const a = await signature();
    await p.mouse.wheel(0, -490);
    await wait(450);
    const b = await signature();
    assert.notEqual(a === b, true);
    await p.mouse.down();
    await p.mouse.move(b1.x + b1.width * 0.64, b1.y + 120, { steps: 15 });
    await p.mouse.up();
    await wait(300);
    assert.notEqual((await signature()) === b, true);
    await p.keyboard.press("Escape");
    await p.locator(".maLegend button").last().click();
    assert.equal(await p.locator(".maLegend button").last().getAttribute("aria-pressed"), "true");
    await click("日K");
    await click("1个月");
    await click("10年");
    await click("3个月");
    await wait(700);

    assert.match(await p.locator(".researchStock .panelhead").innerText(), /2026-09/);
    await click("自定义");
    await p.getByLabel("起始日期").fill("2016-12-27");
    await p.getByLabel("截止日期").fill("2016-12-30");
    await click("应用");
    await p.getByText(/日 K · 4 根/).waitFor();
    await p.getByLabel("截止日期").fill("2031-01-02");
    await p.getByLabel("起始日期").fill("2031-01-01");
    await click("应用");
    await p
      .getByText(/暂无符合条件/)
      .first()
      .waitFor();
    await p.setViewportSize({ width: 390, height: 844 });
    await click("全部");
    await p.getByText(/2428 根/).waitFor();
    await click("月K");
    await p.getByText(/121 根/).waitFor();
    await p.locator(".chartToolbar").scrollIntoViewIfNeeded();
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 390);

    await p.goto(url);
    await p.locator(".warehouse").waitFor();
    await click("10年");
    await p.getByText(/2428 日/).waitFor();
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 390);

    await p.getByText(/幸存者偏差/).waitFor();
    assert.equal(errs.length, 0);
    console.log("Long history browser checks passed");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
