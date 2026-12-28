import { test, expect } from "@playwright/test";
test("open real failure, inspect locals and navigate", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(process.env.PYFORIX_TEST_URL!);
  await page.locator(".session").first().click();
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
  if (process.env.PYFORIX_SCREENSHOT)
    await page.screenshot({
      path: process.env.PYFORIX_SCREENSHOT,
      fullPage: true,
    });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("heading", { name: "Execution explorer" }),
  ).toBeVisible();
  await page.getByText("Query, invariants, memory and calls").click();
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
  await expect(page.getByText(/GC cycles/)).toBeVisible();
  await page.getByLabel("Filter functions").fill("unknown_function");
  await expect(page.getByText("No matching calls")).toBeVisible();
  await page.getByLabel("Filter functions").fill("withdraw");
  await expect(page.getByText("Call tree · first 1 activations")).toBeVisible();
  await page
    .getByText("Test outcomes, exception evidence and comparison")
    .click();
  await page.getByLabel("Compare with").selectOption({ index: 1 });
  await expect(page.getByText(/Candidate divergence in balance/)).toBeVisible();
  await expect(page.getByText(/Possible duplicate deduction/)).toBeVisible();
  await expect(page.getByText(/Observed timing changes/)).toBeVisible();
  await expect(page.getByText(/baseline · highest sampled RSS/)).toBeVisible();
  await expect(page.locator(".paired .point")).toHaveCount(2);
  await expect(page.locator(".paired")).toContainText("balance -= amount");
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
  await expect(page.getByLabel("Event number")).toHaveValue(
    process.env.PYFORIX_LARGE ? "99998" : "9",
  );
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByText("Recording settings")).toBeVisible();
  await page.getByRole("link", { name: "Docs" }).click();
  await expect(page.getByText("Using PyForix")).toBeVisible();
  await page.getByRole("link", { name: "Browse recordings" }).click();
  const count = process.env.PYFORIX_LARGE ? 3 : 2;
  const sessions = page.locator(".session");
  await expect(sessions).toHaveCount(count);
  const failed = page
    .locator("section.row")
    .filter({ hasText: "failed" })
    .first();
  await failed.getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Display name").fill("Duplicate withdrawal");
  await page.getByLabel("Private notes").fill("PRIVATE_NOTE_CANARY");
  await page.getByRole("button", { name: "Save" }).click();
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
