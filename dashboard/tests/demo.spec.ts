import { test, expect } from "@playwright/test";
test("read-only playback and tax evidence", async ({ page }) => {
  const writes: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" || r.url().includes("/api/")) writes.push(r.url());
  });
  await page.goto(process.env.PYFORIX_DEMO_URL!);
  await expect(page.getByRole("link", { name: "GitHub" })).toHaveAttribute(
    "href",
    "https://github.com/Dakshmulundkar/Pyforix",
  );
  await page.getByText("Jump to exception").click();
  await expect(page.getByText(/exception_observed/)).toBeVisible();
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect(page.getByText(/6000/)).toBeVisible();
  await page.getByRole("button", { name: /Candidate ·/ }).click();
  await expect(page.locator("section pre").last()).toContainText("0.28");
  await page.getByRole("button", { name: "RSS event 1", exact: true }).click();
  await expect(page.getByText(/Recorded memory · event #1$/)).toBeVisible();
  await expect(page.getByText(/Python peak/)).toBeVisible();
  expect(writes).toEqual([]);
  expect(await page.locator("input[type=file]").count()).toBe(0);
});
