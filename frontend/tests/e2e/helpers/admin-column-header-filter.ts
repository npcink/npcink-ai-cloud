import { expect, type Page } from '@playwright/test';

const CONFIRM = /^OK$|^确定$/i;
const RESET = /^Reset$|^重置$/i;

export function columnHeaderFilterTrigger(page: Page, column: RegExp) {
  return page.getByRole('button', { name: column });
}

export async function applyColumnHeaderFilter(page: Page, column: RegExp, option: RegExp | string) {
  const trigger = columnHeaderFilterTrigger(page, column);
  await trigger.click();
  const panel = page.locator('[data-ui$="-filter-panel"]');
  await expect(panel).toBeVisible();
  await panel.getByRole('radio', { name: option }).check();
  await panel.getByRole('button', { name: CONFIRM }).click();
  await expect(panel).toHaveCount(0);
}

export async function resetColumnHeaderFilter(page: Page, column: RegExp) {
  const trigger = columnHeaderFilterTrigger(page, column);
  await trigger.click();
  const panel = page.locator('[data-ui$="-filter-panel"]');
  await expect(panel).toBeVisible();
  await panel.getByRole('button', { name: RESET }).click();
  await expect(panel).toHaveCount(0);
}
