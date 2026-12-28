import { test, expect } from "@playwright/test";

test("review a retained rule violation and compare isolated trial outcomes", async ({
  page,
}) => {
  await page.goto(process.env.PYFORIX_TEST_URL!);
  await page.locator(".session").filter({ hasText: "limited" }).click();
  await page.getByRole("link", { name: "invariants" }).click();
  await expect(page.getByText(/Flight history/)).toBeVisible();
  await page.getByRole("button", { name: /nonnegative · violation/ }).click();
  await expect(page.getByLabel("Event number")).not.toHaveValue("1");
  await page.getByRole("button", { name: "Recordings" }).click();
  await page.locator(".session").filter({ hasText: "failed" }).last().click();
  await page.getByRole("link", { name: "flaky" }).click();
  await expect(page.getByText(/Failed runs 2/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: /seed 2 · failed/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: /seed 1 · passed/ }).click();
  await page.getByRole("link", { name: "tests" }).click();
  await expect(page.getByText(/test_trial.*call passed/)).toBeVisible();
});
