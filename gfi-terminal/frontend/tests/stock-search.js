async (page) => {
  // Run with playwright-cli run-code --filename=tests/stock-search.js against local services.
  const check = (value, reason) => { if (!value) throw Error(reason); };
  const input = page.getByRole("combobox", {name:"全局股票搜索"});
  const local = page.getByRole("combobox", {name:"个股搜索"});
  const options = page.getByRole("option");
  const profile = page.locator(".security");
  const waitForStock = async (code, name) => {
    await page.waitForURL("**/stocks?code="+code);
    await profile.getByText(name,{exact:true}).waitFor();
    check((await profile.innerText()).includes("partial"), "missing quality");
  };
  await page.setViewportSize({width:1440,height:950});
  await page.goto("http://localhost:3000/stocks");
  await page.locator(".kchart canvas").waitFor();
  await profile.getByText("2001-08-27").waitFor();
  await page.keyboard.press("Control+k");
  check(await input.evaluate(el=>el===document.activeElement),"focus");
  await input.fill("茅台");
  await page.getByText("正在搜索…").waitFor();
  await options.filter({hasText:"贵州茅台"}).waitFor();
  await input.press("ArrowDown");
  check(await options.first().getAttribute("aria-selected")==="true","arrow down");
  await input.press("Escape");
  check(await options.count()===0,"escape");
  await input.fill("银行");
  await options.nth(1).waitFor();
  await input.press("ArrowUp");
  check(await options.last().getAttribute("aria-selected")==="true","arrow up");
  await input.fill("宁德时代");
  await input.press("Enter");
  await waitForStock("300750.SZ","宁德时代");
  await local.fill("002594");
  await options.filter({hasText:"比亚迪"}).click();
  await waitForStock("002594.SZ","比亚迪");
  await input.fill("无此股票XYZ");
  await page.getByText("未找到匹配的股票").waitFor();
  const pattern="**/api/v1/stocks/search?*";
  let release;
  const blocked = new Promise(resolve => {release=resolve});
  const slow = "**/api/v1/stocks/search?keyword=600519&*";
  await page.route(slow, async route=>{await blocked; await route.continue()});
  try {
    const started = page.waitForRequest(slow);
    await input.fill("600519");
    await started;
    await input.fill("宁德时代");
    await options.filter({hasText:"宁德时代"}).waitFor();
    const finished = page.waitForResponse(slow);
    release();
    await finished;
    check((await options.first().innerText()).includes("宁德时代"),"stale response");
  } finally {
    release();
    await page.unroute(slow);
  }
  await page.route(pattern,route=>route.abort("failed"));
  try {
    await input.fill("贵州茅台");
    await page.getByText(/无法连接本地行情服务/).waitFor();
  } finally {
    await page.unroute(pattern);
  }
  await page.setViewportSize({width:390,height:844});
  await input.fill("920000");
  await options.filter({hasText:"920000.BJ"}).click();
  await waitForStock("920000.BJ","安徽凤凰");
  check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),"mobile overflow");
  await local.fill("600519.sh");
  await local.press("Enter");
  await waitForStock("600519.SH","贵州茅台");
  await page.locator(".kchart canvas").waitFor();
  return "stock search passed";
}
