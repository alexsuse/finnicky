import { expect, test } from '@playwright/test';

// Expected values come from backend/tests/fixtures/synthetic/expected-bank.json
// (hand-calculated, synthetic data only).
const fixtures = '../backend/tests/fixtures/synthetic';

test('owner imports a synthetic OFX statement and reviews the combined month', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('Senha').fill('synthetic-browser-test-password');
  await page.getByRole('button', { name: 'Entrar' }).click();

  // The card bill first, so the 2026-12-04 debit can be linked as its payment.
  await page.getByRole('button', { name: 'Importar faturas e extratos' }).click();
  await page.getByLabel('Arquivos PDF das faturas ou OFX dos extratos').setInputFiles([
    `${fixtures}/layout-exercise.pdf`,
    `${fixtures}/synthetic-bank-statement.ofx`,
  ]);
  await page.getByRole('button', { name: 'Importar 2 arquivos selecionados' }).click();
  const uploaded = page.getByRole('region', { name: 'Resultado do envio', exact: true });
  const bill = uploaded.getByRole('listitem').filter({ hasText: 'layout-exercise.pdf' });
  const statement = uploaded.getByRole('listitem')
    .filter({ hasText: 'synthetic-bank-statement.ofx' });
  await expect(bill).toContainText('Fatura do cartão');
  await expect(statement).toContainText('Aceita');
  await expect(statement).toContainText('Extrato da conta');
  await expect(statement.getByRole('button', { name: 'Ver extrato 2026-11' })).toBeVisible();
  await expect(statement.getByRole('link', { name: 'Baixar OFX original' })).toBeVisible();

  // The statement's month link opens the Extrato view.
  await statement.getByRole('button', { name: 'Ver extrato 2026-12' }).click();
  await expect(page.getByRole('heading', { name: 'Extrato da conta' })).toBeVisible();
  await expect(page.getByLabel('Mês do lançamento')).toHaveValue('2026-12');
  await expect(page.getByRole('region', { name: 'Entradas', exact: true })).toContainText('R$ 20,00');
  await expect(page.getByRole('region', { name: 'Saídas', exact: true })).toContainText('R$ 89,90');
  await expect(page.getByRole('region', { name: 'Pagamentos de fatura', exact: true }))
    .toContainText('R$ 432,00');
  await expect(page.getByRole('region', { name: 'Transferências', exact: true })).toContainText('R$ 300,00');
  await expect(page.getByRole('region', { name: 'Saldo do mês', exact: true })).toContainText('-R$ 69,90');
  const rows = page.getByRole('region', { name: 'Lançamentos da conta', exact: true }).getByRole('row');
  const payment = rows.filter({ hasText: 'SINTETICO DEB AUTOMATICO' });
  await expect(payment).toContainText('Pagamento de fatura');
  await expect(payment).toContainText('04/12/2026');
  await expect(payment).toContainText('-R$ 432,00');
  await page.getByRole('combobox', { name: 'Tratamento' })
    .selectOption({ label: 'Pagamento de fatura' });
  await expect(rows).toHaveCount(2); // header + the single card payment

  // A month without a statement says so.
  await page.getByRole('button', { name: 'Próximo mês' }).click();
  await expect(page.getByRole('alert')).toHaveText('Nenhum extrato disponível para este mês.');

  await page.getByRole('button', { name: 'Visão geral' }).click();
  const monthInput = page.getByLabel('Mês de referência');
  await page.getByRole('button', { name: 'Mês anterior' }).click();
  await expect(monthInput).toHaveValue('2026-12');
  await expect(page.getByRole('region', { name: 'Gasto total', exact: true })).toContainText('R$ 501,90');
  await expect(page.getByRole('region', { name: 'Entradas', exact: true })).toContainText('R$ 20,00');
  await expect(page.getByRole('region', { name: 'Saldo', exact: true })).toContainText('-R$ 481,90');
  await expect(page.getByRole('region', { name: 'Faturas pagas neste mês', exact: true }))
    .toContainText('dezembro de 2026');

  // Integrated month: the December bill's card rows interleaved with December account rows.
  const integrated = page.getByRole('region', { name: 'Lançamentos do mês', exact: true });
  const integratedRows = integrated.getByRole('row');
  const billPayment = integratedRows.filter({ hasText: 'SINTETICO DEB AUTOMATICO' });
  await expect(billPayment).toContainText('Pagamento de fatura: não conta como gasto');
  await expect(billPayment).toContainText('-R$ 432,00');
  await expect(integrated.getByRole('rowheader', { name: /Sem data da compra/ })).toBeVisible();
  await expect(integratedRows.filter({ hasText: 'Cartão final' }).first()).toBeVisible();
  await integrated.getByRole('combobox', { name: 'Origem' }).selectOption({ label: 'Só conta' });
  await expect(integratedRows).toHaveCount(5); // header + 4 December account rows
  await integrated.getByLabel('Ocultar transferências e pagamentos de fatura').check();
  await expect(integratedRows).toHaveCount(3); // header + pharmacy purchase and its refund

  await page.getByRole('button', { name: 'Categorizar agora' }).click();
  await expect(page.getByRole('heading', { name: 'Categorizar estabelecimentos' })).toBeVisible();
  await page.getByRole('region', { name: 'Fila de estabelecimentos', exact: true })
    .getByRole('button', { name: 'SINTETICO APLICACAO CDB' }).click();
  await expect(page.getByRole('heading', { name: 'SINTETICO APLICACAO CDB' })).toBeVisible();
  // The rows the choice will change are previewed with their dates.
  const preview = page.getByRole('table', { name: 'Lançamentos deste estabelecimento' });
  await expect(page.getByText('O lançamento afetado')).toBeVisible();
  await expect(preview.getByRole('row')).toHaveCount(2);
  await expect(preview).toContainText('10/11/2026');
  await expect(preview).toContainText('Conta ••9990');
  await expect(preview).toContainText('-R$ 1.000,00');
  await page.getByRole('radio', { name: 'Transferência' }).check();
  // A new category can be created inline and is selected right away.
  await page.getByRole('button', { name: '+ Nova categoria' }).click();
  await page.getByLabel('Nome da nova categoria').fill('Investimentos sintéticos');
  await page.getByRole('button', { name: 'Criar categoria' }).click();
  await expect(page.getByRole('status').filter({ hasText: /^Categoria/ }))
    .toHaveText('Categoria “Investimentos sintéticos” criada e selecionada.');
  await expect(page.getByRole('combobox', { name: 'Categoria' }))
    .toHaveValue(/.+/);
  await expect(page.getByRole('combobox', { name: 'Categoria' }).locator('option:checked'))
    .toHaveText('Investimentos sintéticos');
  await page.getByRole('button', { name: 'Salvar e avançar' }).click();
  await expect(page.getByRole('status').filter({ hasText: /^Aplicado/ }))
    .toHaveText('Aplicado a 1 lançamento da conta.');
  await expect(page.getByRole('heading', { name: 'SINTETICO APLICACAO CDB' })).toHaveCount(0);

  // A refund is a variant of its merchant: it is offered as similar and can share the choice.
  await page.getByRole('button', { name: 'Todos', exact: true }).click();
  await page.getByRole('region', { name: 'Fila de estabelecimentos', exact: true })
    .getByRole('button', { name: 'Mercado Exemplo', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Mercado Exemplo', exact: true })).toBeVisible();
  const similar = page.getByRole('group', { name: 'Aplicar também a estabelecimentos semelhantes' });
  const refund = similar.getByRole('checkbox', { name: /Estorno Mercado Exemplo/ });
  await refund.check();
  await page.getByRole('combobox', { name: 'Categoria', exact: true })
    .selectOption({ label: 'Investimentos sintéticos' });
  await page.getByRole('button', { name: 'Salvar e avançar' }).click();
  await expect(page.getByRole('status').filter({ hasText: /^Aplicado/ }))
    .toHaveText(/^Aplicado a \d+ lançamentos do cartão em 2 estabelecimentos\.$/);
});
