import { expect, test } from "@playwright/test";

test("Use a previous recording, then compare the selected local Git revision", async ({
  page,
}) => {
  await page.goto(process.env.PYFORIX_TEST_URL!);
  await expect(page.locator(".session")).toHaveCount(3);
  await page.locator(".session").first().click();
  await page.getByRole("link", { name: "compare" }).click();
  await expect(page.getByText(/Showing the previous run/)).toBeVisible();
  await expect(
    page.getByLabel("Compare with").locator("option:checked"),
  ).toContainText("Previous run");
  await expect(page.getByText(/Candidate divergence in balance/)).toBeVisible();
  await page.locator(".gitHistory summary").click();
  await page.getByLabel("Local Git revision").selectOption({ index: 1 });
  await expect(
    page.getByText(/No changes visible in the masked source/),
  ).toBeVisible();
  await page.getByLabel("Compare with").selectOption({ index: 2 });
  await expect(
    page.getByLabel("Compare with").locator("option:checked"),
  ).toContainText("fixed.py");
});
