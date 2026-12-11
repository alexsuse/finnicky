import { expect, test } from '@playwright/test';

test('owner imports a synthetic bill, edits it, and signs out', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Senha').fill('synthetic-browser-test-password');
  await page.getByRole('button', { name: 'Entrar' }).click();
  await page.getByRole('button', { name: 'Importar faturas' }).click();
  await page.getByRole('button', { name: 'Verificar pasta de faturas' }).click();
  await expect(page.getByText('synthetic-statement.pdf')).toBeVisible();
  await expect(page.getByText('Aceita', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Mês em detalhe' }).click();
  await expect(page.getByRole('region', { name: 'Gastos do mês' })).toContainText('412,00');

  await page.getByLabel('Nome', { exact: true }).fill('Categoria sintética');
  await page.getByRole('button', { name: 'Adicionar' }).click();
  const category = page.getByRole('combobox', { name: /^Categoria de / }).first();
  await category.selectOption({ label: 'Categoria sintética' });
  await expect(category.locator('option:checked')).toHaveText('Categoria sintética');

  await page.getByRole('button', { name: 'Histórico mensal' }).click();
  await expect(page.getByRole('heading', { name: 'Evolução dos gastos' })).toBeVisible();
  await page.getByRole('button', { name: 'Sair' }).click();
  await expect(page.getByRole('heading', { name: 'Entrar' })).toBeVisible();
  expect((await page.request.get('/api/months/2026-12')).status()).toBe(401);
});
