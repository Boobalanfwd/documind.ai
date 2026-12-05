import { test, expect } from "@playwright/test";
test("displays live dependency results from the backend", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "System health" })).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("4 of 4 connected");
  await expect(page.getByText("Connected", { exact: true })).toHaveCount(4);
});
