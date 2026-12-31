import { test, expect } from "@playwright/test";
test("open real failure, inspect locals and navigate", async ({ page }) => {
  test.setTimeout(60000);
  const errors: string[] = [];
  const paths: string[] = [];
  page.on("request", (r) => paths.push(new URL(r.url()).pathname));
  page.on("pageerror", (e) => errors.push(e.message));
  const external: string[] = [];
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (
      ["http:", "https:"].includes(url.protocol) &&
      url.origin !== new URL(process.env.PYFORIX_TEST_URL!).origin
    ) {
      external.push(url.origin);
      return route.abort();
    }
    return route.continue();
  });
  await page.goto(process.env.PYFORIX_TEST_URL!);
  await expect(page.locator(".session").first()).toContainText("buggy.py");
  await page.locator(".session").first().click();
  await expect(page.locator(".views button")).toHaveCount(0);
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  const playback = page.getByRole("button", { name: "Play or pause" });
  await page.getByLabel("Playback speed").selectOption("4");
  const timeline = page.getByRole("slider", { name: "Timeline" });
  const last = Number(await timeline.getAttribute("max"));
  expect(last).toBeGreaterThan(1);
  for (const pass of ["cold", "warm"]) {
    const watch = await timeline.evaluateHandle((slider) => {
      const workspace = document.querySelector(".workspace")!;
      const events: number[] = [];
      let flashes = 0;
      const observer = new MutationObserver((changes) => {
        for (const change of changes) {
          if (change.target === slider)
            events.push(Number((slider as HTMLInputElement).value));
          else if (workspace.classList.contains("pending")) flashes++;
        }
      });
      observer.observe(workspace, { attributeFilter: ["class"] });
      observer.observe(slider, { attributeFilter: ["aria-valuetext"] });
      return { observer, events, flashes: () => flashes };
    });
    const start = Date.now();
    await playback.click();
    await expect(playback).toBeDisabled({ timeout: 10000 });
    await expect(playback).toHaveAttribute("aria-pressed", "false");
    const result = await watch.evaluate(({ observer, events, flashes }) => {
      observer.disconnect();
      return { events, flashes: flashes() };
    });
    await watch.dispose();
    console.log(pass, Date.now() - start, "ms, pending frames", result.flashes);
    expect(result.flashes).toBe(0);
    expect(result.events).toEqual(
      Array.from({ length: last - 1 }, (_, i) => i + 2),
    );
    await expect(page.locator(".monaco-editor").first()).toBeVisible();
    await page.getByRole("button", { name: "First retained event" }).click();
  }
  await page.getByRole("button", { name: "Breakpoint", exact: true }).click();
  await page
    .getByLabel("Breakpoint condition")
    .fill('variable = "balance" AND value < 8000');
  await page.getByRole("button", { name: "Play to match" }).click();
  await expect(page.getByLabel("Event number")).toHaveValue("10");
  await expect(playback).toHaveAttribute("aria-pressed", "false");
  await page.getByRole("button", { name: /AssertionError #/ }).click();
  await expect(page.getByText("exception_observed")).toBeVisible();
  await page.getByRole("button", { name: "Step back" }).click();
  await expect(page.getByText("6000", { exact: true })).toBeVisible();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByText("8000", { exact: true })).toBeVisible();
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await page.getByRole("button", { name: "balance", exact: true }).click();
  await expect(page.getByText("Binding history")).toBeVisible();
  await page.getByLabel("Expected value").fill("8000");
  await page.getByLabel("Expected value").press("Enter");
  await expect(
    page.getByText("Final observation differs from 8000"),
  ).toBeVisible();
  const fixed = page
    .getByLabel("Trusted baseline")
    .locator("option")
    .filter({ hasText: "fixed.py" })
    .first();
  await expect(fixed).toHaveCount(1);
  await page
    .getByLabel("Trusted baseline")
    .selectOption((await fixed.getAttribute("value")) ?? "");
  await expect(page.getByText("First difference")).toBeVisible();
  await page.getByRole("button", { name: "Watch", exact: true }).click();
  await expect(page.locator(".watchRow")).toContainText("8000");
  await page.getByLabel("Remove watch balance").click();
  await expect(page.locator(".watchRow")).toHaveCount(0);
  expect(external).toEqual([]);
  expect(paths.some((p) => /\/(metrics|findings|tests)$/.test(p))).toBe(false);
  await page.getByLabel("Filter locals").fill("bal");
  await expect(
    page.getByRole("button", { name: "amount", exact: true }),
  ).toHaveCount(0);
  await page.getByLabel("Filter locals").clear();
  await page.getByRole("button", { name: "Bookmark event" }).click();
  await page.getByRole("button", { name: "Step forward" }).click();
  await expect(page.getByText("6000", { exact: true })).toBeVisible();
  await page.locator(".pins").getByText("#9", { exact: true }).click();
  await expect(page.getByText("8000", { exact: true })).toBeVisible();
  await page.getByLabel("Playback speed").selectOption("2");
  await page.keyboard.press("Control+k");
  const quick = page.getByRole("combobox", {
    name: "Search views, files and events",
  });
  await quick.fill("#10");
  await expect(
    page.getByRole("option", { name: /Jump to #10/i }),
  ).toBeVisible();
  await quick.press("Enter");
  await expect(page.getByLabel("Event number")).toHaveValue("10");
  await page.getByRole("button", { name: "Quick jump" }).click();
  await quick.fill("bookmark");
  await quick.press("Enter");
  await expect(page.getByLabel("Event number")).toHaveValue("9");
  await page.getByRole("button", { name: "Toggle sidebar" }).click();
  await expect(
    page.getByRole("button", { name: "Toggle sidebar" }),
  ).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Toggle sidebar" }).click();
  await page.getByRole("button", { name: "Keyboard shortcuts" }).click();
  await page.keyboard.press("Escape");
  const accessible = await page.locator("body").ariaSnapshot();
  expect(accessible).toContain('navigation "Recording views"');
  expect(accessible).toContain('slider "Timeline"');
  expect(accessible).toContain('spinbutton "Event number"');
  const previous = page.getByRole("button", { name: "Step back" });
  await previous.focus();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("button", { name: "Play or pause" }),
  ).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("button", { name: "Step forward" }),
  ).toBeFocused();
  const eventNumber = page.getByLabel("Event number");
  const selected = await eventNumber.inputValue();
  await page.keyboard.press("Shift+ArrowRight");
  await expect(eventNumber).toHaveValue(selected);
  await expect(page.getByRole("slider", { name: "Timeline" })).toHaveAttribute(
    "aria-valuetext",
    new RegExp(`^Event ${selected} of \\d+$`),
  );
  const play = page.getByRole("button", { name: "Play or pause" });
  await expect(play).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("code[role=status]")).toContainText(
    `Event ${selected}`,
  );
  if (process.env.PYFORIX_SCREENSHOT) {
    await page.setViewportSize({ width: 1540, height: 960 });
    await page.getByRole("button", { name: "balance", exact: true }).focus();
    await page.mouse.move(0, 0);
    await page.screenshot({
      path: process.env.PYFORIX_SCREENSHOT,
      fullPage: true,
    });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("heading", { name: "Execution explorer" }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.getByRole("link", { name: "query" }).click();
  await page.goBack();
  await expect(page.getByLabel("Event number")).toHaveValue("9");
  await page.goForward();
  await page.getByRole("button", { name: "Find events" }).click();
  await expect(
    page.getByRole("button", { name: /withdraw balance 8000/ }),
  ).toBeVisible();
  await page
    .getByLabel("Historical query")
    .fill(
      "FIND FUNCTIONS WHERE duration_ms >= 0 ORDER BY duration_ms DESC LIMIT 1",
    );
  await page.getByRole("button", { name: "Find events" }).click();
  await expect(page.getByRole("button", { name: /#\d+ .* ms/ })).toBeVisible();
  await page.getByRole("button", { name: "More results" }).click();
  await expect(
    page.getByRole("button", { name: "First results" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "memory" }).click();
  await expect(page.getByText(/GC cycles/)).toBeVisible();
  await page.getByRole("link", { name: "call graph" }).click();
  await page.getByLabel("Filter functions").fill("unknown_function");
  await expect(page.getByText("No matching calls")).toBeVisible();
  await page.getByLabel("Filter functions").fill("withdraw");
  await expect(page.getByText("Call tree · first 1 activations")).toBeVisible();
  await expect(page.locator(".react-flow__node")).toHaveCount(1);
  await page.getByRole("link", { name: "compare" }).click();
  await page.getByLabel("Compare with").selectOption({ index: 1 });
  await expect(page.getByText(/Candidate divergence in balance/)).toBeVisible();
  await expect(page.getByText(/Possible duplicate deduction/)).toBeVisible();
  await expect(page.getByText(/Observed timing changes/)).toBeVisible();
  await expect(page.getByText(/baseline · highest sampled RSS/)).toBeVisible();
  await expect(page.locator(".paired .point")).toHaveCount(2);
  await expect(page.locator(".paired")).toContainText("balance -= amount");
  if (process.env.PYFORIX_COMPARISON_SCREENSHOT) {
    await page.setViewportSize({ width: 1540, height: 960 });
    await page.mouse.move(0, 0);
    await page.screenshot({
      path: process.env.PYFORIX_COMPARISON_SCREENSHOT,
      fullPage: true,
    });
  }
  if (process.env.PYFORIX_LARGE) {
    await page.setViewportSize({ width: 1400, height: 900 });
    await page.getByRole("button", { name: "Recordings" }).click();
    await page.locator(".session").filter({ hasText: "100001 events" }).click();
    await expect(page.getByText(/Enable capture_source/)).toBeVisible();
    const seq = page.getByLabel("Event number");
    const start = Date.now();
    for (const n of [999, 25000, 1234, 98765, 202, 99999])
      await seq.fill(String(n));
    await expect(page.getByText("49998", { exact: true })).toBeVisible();
    await expect(seq).toHaveValue("99999");
    console.log(
      "100k six jumps to correct final value, ms",
      Date.now() - start,
    );
    await page.getByRole("button", { name: "Step back" }).click();
    await expect(page.getByText("49997", { exact: true })).toBeVisible();
  }
  await page.getByRole("link", { name: "variables" }).click();
  await page
    .getByLabel("Find variable")
    .fill(process.env.PYFORIX_LARGE ? "value" : "balance");
  await page
    .getByRole("button", {
      name: process.env.PYFORIX_LARGE ? "f1 · value" : "f2 · balance",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("button", { name: /#\d+ create/ }).first(),
  ).toBeVisible();
  await page.getByRole("link", { name: "overview" }).click();
  await expect(page.getByText("Effective recording options")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Effective recording options")).toBeVisible();
  await page.getByRole("link", { name: "explorer" }).click();
  await expect(page.getByLabel("Event number")).toHaveValue(
    process.env.PYFORIX_LARGE ? "99998" : "9",
  );
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page.getByText("Recording settings")).toBeVisible();
  await page.getByRole("link", { name: "Docs" }).click();
  await expect(page.getByText("Using PyForix")).toBeVisible();
  await page.getByRole("link", { name: "Browse recordings" }).click();
  const count = process.env.PYFORIX_LARGE ? 3 : 2;
  const sessions = page.locator(".session");
  await expect(sessions).toHaveCount(count);
  await page.getByText("Exception groups", { exact: true }).click();
  await page
    .locator(".issues button")
    .filter({ hasText: "AssertionError" })
    .click();
  await expect(sessions).toHaveCount(1);
  await page.getByLabel("Clear search").click();
  await expect(sessions).toHaveCount(count);
  const failed = page
    .locator("section.row")
    .filter({ hasText: "failed" })
    .first();
  await failed.getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Display name").fill("Duplicate withdrawal");
  await page.getByLabel("Private notes").fill("PRIVATE_NOTE_CANARY");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(failed).toContainText("Duplicate withdrawal");
  const download = page.waitForEvent("download");
  await failed.getByLabel("Export sanitized recording").click();
  const transfer = await download;
  const file = await transfer.path();
  const { readFile } = await import("node:fs/promises");
  const raw = await readFile(file, "utf8");
  expect(raw).not.toContain("PRIVATE_NOTE_CANARY");
  expect(JSON.parse(raw).payload[1]).toBe("failed");
  await page.locator('input[type="file"]').setInputFiles(file);
  await expect(sessions).toHaveCount(count + 1);
  await page
    .getByLabel("Search displayed sessions")
    .fill("Duplicate withdrawal");
  await expect(sessions).toHaveCount(1);
  await page.getByLabel("Search displayed sessions").clear();
  await expect(sessions).toHaveCount(count + 1);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByLabel("Delete session").first().click();
  await expect(sessions).toHaveCount(count);
  await expect(failed).toContainText("Duplicate withdrawal");
  expect(errors).toEqual([]);
});
