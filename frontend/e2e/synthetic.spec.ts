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

  const holderFilter = page.getByRole('combobox', { name: 'Titular', exact: true });
  await holderFilter.selectOption({ label: 'Ana Exemplo · Final 1001' });
  await expect(page.getByRole('region', { name: 'Gastos do mês' })).toContainText('200,00');
  const transactions = page.getByRole('table');
  await expect(transactions.getByRole('cell', { name: /Ana Exemplo/ }).first()).toBeVisible();
  await expect(transactions.getByRole('combobox', { name: /Titular do cartão/ })).toHaveCount(0);
  await page.getByLabel('Nome', { exact: true }).fill('Categoria sintética');
  await page.getByRole('button', { name: 'Adicionar' }).click();
  const category = page.getByRole('combobox', { name: /^Categoria de / }).first();
  await category.selectOption({ label: 'Categoria sintética' });
  await expect(category.locator('option:checked')).toHaveText('Categoria sintética');
  await page.getByRole('combobox', { name: 'Categoria', exact: true })
    .selectOption({ label: 'Categoria sintética' });
  await expect(page.getByRole('region', { name: 'Gastos do mês' })).toContainText('100,00');
  await page.getByRole('button', { name: 'Limpar filtros' }).click();

  await page.getByRole('button', { name: 'Final 1001 · Ana Exemplo' }).click();
  await expect(page.getByRole('heading', { name: 'Detalhe por cartão' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Gastos do cartão' })).toContainText('200,00');
  await page.getByRole('combobox', { name: 'Cartão', exact: true })
    .selectOption({ label: 'Final 2002 · Bruno Exemplo' });
  await expect(page.getByRole('region', { name: 'Gastos do cartão' })).toContainText('207,00');
  const assignment = page.getByRole('combobox', { name: 'Titular do cartão final 2002' });
  await assignment.selectOption({ label: 'Cadastrar Bruno Exemplo · Final 2002' });
  await expect(assignment.locator('option:checked')).toHaveText('Bruno Exemplo');

  await page.getByRole('button', { name: 'Histórico mensal' }).click();
  await expect(page.getByRole('heading', { name: 'Evolução dos gastos' })).toBeVisible();
  await page.getByRole('button', { name: 'Sair' }).click();
  await expect(page.getByRole('heading', { name: 'Entrar' })).toBeVisible();
  expect((await page.request.get('/api/months/2026-12')).status()).toBe(401);
});
