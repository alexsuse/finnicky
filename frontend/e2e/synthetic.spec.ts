import { expect, test } from '@playwright/test';

test('owner uploads a synthetic bill, edits it, and signs out', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Senha').fill('synthetic-browser-test-password');
  await page.getByRole('button', { name: 'Entrar' }).click();
  await page.getByRole('button', { name: 'Importar faturas' }).click();
  // The synthetic server also configures an inbox, so the scan action is offered too.
  await expect(page.getByRole('button', { name: 'Verificar pasta de faturas' })).toBeVisible();
  // With nothing selected the upload is disabled and secondary; selecting a file
  // promotes it to the primary action.
  const importButton = page.getByRole('button', { name: 'Importar PDF selecionado' });
  await expect(importButton).toBeDisabled();
  await expect(importButton).not.toHaveClass(/\bprimary-button\b/);
  await page.getByLabel('Arquivos PDF das faturas')
    .setInputFiles('../backend/tests/fixtures/synthetic/layout-exercise.pdf');
  await expect(importButton).toBeEnabled();
  await expect(importButton).toHaveClass(/\bprimary-button\b/);
  await expect(importButton).toHaveCSS('background-color', 'rgb(22, 63, 56)');
  await importButton.click();
  const uploaded = page.getByRole('region', { name: 'Resultado do envio' });
  await expect(uploaded.getByText('layout-exercise.pdf')).toBeVisible();
  await expect(uploaded.getByText('Aceita', { exact: false })).toBeVisible();
  await expect(uploaded.getByRole('button', { name: 'Ver mês 2026-12' })).toBeVisible();
  await expect(uploaded.getByRole('link', { name: 'Baixar PDF original' })).toBeVisible();
  // The credit-card bill view replaces the former "Mês em detalhe" and "Cartões" tabs.
  const nav = page.getByRole('navigation', { name: 'Visualização' });
  await expect(nav.getByRole('button', { name: 'Mês em detalhe' })).toHaveCount(0);
  await expect(nav.getByRole('button', { name: 'Cartões', exact: true })).toHaveCount(0);
  await nav.getByRole('button', { name: 'Cartão de crédito' }).click();
  await expect(nav.getByRole('button', { name: 'Cartão de crédito' }))
    .toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('heading', { name: 'Cartão de crédito', level: 1 })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Gastos do mês' })).toContainText('412,00');

  // Month navigation crosses months, including ones without a bill.
  const monthInput = page.getByLabel('Mês de vencimento');
  await page.getByRole('button', { name: 'Mês anterior' }).click();
  await expect(monthInput).toHaveValue('2026-11');
  await expect(page.getByRole('alert')).toHaveText('Nenhuma fatura disponível para este mês.');
  await page.getByRole('button', { name: 'Próximo mês' }).click();
  await page.getByRole('button', { name: 'Próximo mês' }).click();
  await expect(monthInput).toHaveValue('2027-01');
  await page.getByRole('button', { name: 'Mês anterior' }).click();
  await expect(monthInput).toHaveValue('2026-12');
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
  // Merchant-wide category (CAT-02): the change is announced with its row count.
  await expect(page.getByRole('region', { name: 'Lançamentos' }).getByRole('status'))
    .toHaveText(/^Categoria aplicada a \d+ lançamentos? deste estabelecimento\.$/);
  await page.getByRole('combobox', { name: 'Categoria', exact: true })
    .selectOption({ label: 'Categoria sintética' });
  await expect(page.getByRole('region', { name: 'Gastos do mês' })).toContainText('100,00');
  await page.getByRole('button', { name: 'Limpar filtros' }).click();

  // Choosing a card in "Por cartão" filters the same view to that card.
  await page.getByRole('button', { name: 'Final 1001 · Ana Exemplo' }).click();
  await expect(page.getByRole('heading', { name: 'Cartão de crédito', level: 1 })).toBeVisible();
  const cardFilter = page.getByRole('combobox', { name: 'Cartão', exact: true });
  await expect(cardFilter.locator('option:checked')).toHaveText('Final 1001 · Ana Exemplo');
  await expect(page.getByRole('region', { name: 'Gastos do cartão' })).toContainText('200,00');
  await expect(page.getByRole('region', { name: 'Por cartão' })).toHaveCount(0);
  await expect(page.getByRole('combobox', { name: 'Titular', exact: true })).toHaveCount(0);
  await cardFilter.selectOption({ label: 'Final 2002 · Bruno Exemplo' });
  await expect(page.getByRole('region', { name: 'Gastos do cartão' })).toContainText('207,00');
  const assignment = page.getByRole('combobox', { name: 'Titular do cartão final 2002' });
  await assignment.selectOption({ label: 'Cadastrar Bruno Exemplo · Final 2002' });
  await expect(assignment.locator('option:checked')).toHaveText('Bruno Exemplo');
  // Back to every card: the month totals and card breakdown return.
  await cardFilter.selectOption({ label: 'Todos os cartões' });
  await expect(page.getByRole('region', { name: 'Gastos do mês' })).toContainText('412,00');
  await expect(page.getByRole('region', { name: 'Por cartão' })).toBeVisible();

  await page.getByRole('button', { name: 'Histórico mensal' }).click();
  await expect(page.getByRole('heading', { name: 'Evolução dos gastos' })).toBeVisible();
  await page.getByRole('button', { name: 'Sair' }).click();
  await expect(page.getByRole('heading', { name: 'Entrar' })).toBeVisible();
  expect((await page.request.get('/api/months/2026-12')).status()).toBe(401);
});
