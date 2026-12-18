import { expect, test } from '@playwright/test';

// Runs after bank.spec.ts on the same synthetic database: the December 2026 bill
// (layout-exercise.pdf) and the synthetic OFX covering November and December 2026.
// Values are hand-calculated in bank.spec.ts and backend/tests/test_period.py:
// November: account expenses 732.00, income 5000.00, no bill. December: 412.00 + 89.90 =
// 501.90, income 20.00. October has no data at all.

test('owner selects a period of months in Visão geral and Extrato', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Senha').fill('synthetic-browser-test-password');
  await page.getByRole('button', { name: 'Entrar' }).click();
  await expect(page.getByLabel('Mês de referência')).toHaveValue('2026-12');

  // Presets count back from the latest month with data (December 2026).
  await page.getByRole('group', { name: 'Mês ou período' })
    .getByRole('button', { name: 'Período', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Seu período, cartões e conta' })).toBeVisible();
  const presets = page.getByRole('group', { name: 'Períodos sugeridos' });
  await expect(presets.getByRole('button', { name: 'Últimos 3 meses' }))
    .toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByLabel('De', { exact: true })).toHaveValue('2026-10');
  await expect(page.getByLabel('Até', { exact: true })).toHaveValue('2026-12');

  // Missing months are listed, not counted as zero.
  await expect(page.getByRole('complementary', { name: 'Período incompleto' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Gasto total', exact: true }))
    .toContainText('R$ 1.233,90');
  await expect(page.getByRole('region', { name: 'Entradas', exact: true }))
    .toContainText('R$ 5.020,00');
  await expect(page.getByRole('region', { name: 'Saldo', exact: true }))
    .toContainText('R$ 3.786,10');
  const months = page.getByRole('region', { name: 'Mês a mês', exact: true }).getByRole('row');
  await expect(months).toHaveCount(4);
  const october = months.filter({ hasText: 'outubro de 2026' });
  await expect(october).toContainText('Sem dados');
  await expect(october).not.toContainText('R$');
  await expect(months.filter({ hasText: 'novembro de 2026' })).toContainText('Incompleto');
  await expect(months.filter({ hasText: 'dezembro de 2026' })).toContainText('Completo');

  // Bills due in the period and payments posted in it are two lists; amounts due not summed.
  await expect(page.getByRole('region', { name: 'Faturas com vencimento no período' }))
    .toContainText('Fatura de dezembro de 2026');
  await expect(page.getByRole('region', { name: 'Pagamentos de fatura no período' }))
    .toContainText('Pago em 04/12/2026');

  // The timeline is each month's timeline in month order, under month headers.
  const timeline = page.getByRole('region', { name: 'Lançamentos do período', exact: true });
  await expect(timeline.getByRole('rowheader', { name: 'novembro de 2026' })).toBeVisible();
  await expect(timeline.getByRole('rowheader', { name: 'dezembro de 2026' })).toBeVisible();
  await expect(timeline.getByRole('rowheader', { name: /Sem data da compra/ })).toBeVisible();

  // ‹ moves by the period's length; a period without data says so.
  await page.getByRole('button', { name: 'Período anterior' }).click();
  await expect(page.getByLabel('De', { exact: true })).toHaveValue('2026-07');
  await expect(page.getByLabel('Até', { exact: true })).toHaveValue('2026-09');
  await expect(page.getByRole('alert'))
    .toHaveText('Nenhuma fatura ou extrato disponível neste período.');
  await presets.getByRole('button', { name: 'Este ano' }).click();
  await expect(page.getByLabel('De', { exact: true })).toHaveValue('2026-01');
  await expect(presets.getByRole('button', { name: 'Últimos 12 meses' }))
    .toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('region', { name: 'Gasto total', exact: true }))
    .toContainText('R$ 1.233,90');

  // Extrato keeps the period; partial coverage is marked in period views.
  await presets.getByRole('button', { name: 'Últimos 3 meses' }).click();
  await page.getByRole('button', { name: 'Extrato', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Extrato da conta no período' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Entradas', exact: true }))
    .toContainText('R$ 5.020,00');
  await expect(page.getByRole('region', { name: 'Saídas', exact: true }))
    .toContainText('R$ 821,90');
  await expect(page.getByRole('region', { name: 'Saldo do período', exact: true }))
    .toContainText('R$ 4.198,10');
  await expect(page.getByRole('complementary', { name: 'Período incompleto' }))
    .toContainText('sem extrato');
  const bankMonths = page.getByRole('region', { name: 'Mês a mês', exact: true }).getByRole('row');
  await expect(bankMonths.filter({ hasText: 'outubro de 2026' })).toContainText('Sem extrato');

  // Cartão de crédito stays one month: the period's last month, with a note.
  await page.getByRole('button', { name: 'Cartão de crédito' }).click();
  await expect(page.getByRole('note')).toContainText('último mês do período');
  await expect(page.getByLabel('Mês de vencimento')).toHaveValue('2026-12');

  // Back to a single month.
  await page.getByRole('button', { name: 'Visão geral' }).click();
  await page.getByRole('group', { name: 'Mês ou período' })
    .getByRole('button', { name: 'Mês', exact: true }).click();
  await expect(page.getByLabel('Mês de referência')).toHaveValue('2026-12');
  await expect(page.getByRole('region', { name: 'Gasto total', exact: true }))
    .toContainText('R$ 501,90');
});
