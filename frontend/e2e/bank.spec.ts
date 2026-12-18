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

  // "Por categoria" is a native disclosure, collapsed by default.
  const overviewCategories = page.getByRole('region', { name: 'Por categoria', exact: true });
  const categoriesDisclosure = overviewCategories.locator('details');
  const categoriesToggle = overviewCategories.locator('summary');
  const firstCategory = overviewCategories.locator('.amount-row').first();
  await expect(categoriesToggle).toContainText('Por categoria');
  await expect(categoriesToggle).toContainText(/\d+ categorias? · cartões e conta/);
  await expect(categoriesDisclosure).not.toHaveAttribute('open');
  await expect(firstCategory).toBeHidden();
  await categoriesToggle.click();
  await expect(categoriesDisclosure).toHaveAttribute('open');
  await expect(firstCategory).toBeVisible();
  await expect(firstCategory).toContainText('R$');
  await categoriesToggle.press('Enter'); // keyboard closes it again
  await expect(firstCategory).toBeHidden();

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

  // History: card bills by due month, account rows by posting month, same totals as the
  // Visão geral. Only the December bill and the Nov-Dec statement exist in this database,
  // so the default window is November..December (first to last month with data).
  // November: account expenses 150 + 150 + 432 = 732.00, income 5000.00, net 4268.00.
  // December: 412.00 + 89.90 = 501.90, income 20.00, net -481.90.
  await page.getByRole('button', { name: 'Histórico mensal' }).click();
  const historyPeriod = page.getByRole('region', { name: 'Período do histórico' });
  await expect(historyPeriod.getByLabel('De')).toHaveValue('2026-11');
  await expect(historyPeriod.getByLabel('Até')).toHaveValue('2026-12');
  await expect(historyPeriod.getByRole('combobox', { name: 'Origem' }))
    .toHaveValue('combined');
  const historyTable = page.getByRole('region', { name: 'Meses do período' });
  const historyRows = historyTable.getByRole('row');
  await expect(historyRows).toHaveCount(3); // header + November, December

  // A month without a bill or statement is labelled, never zero.
  await historyPeriod.getByLabel('De').fill('2026-10');
  await expect(historyRows).toHaveCount(4);
  const october = historyRows.filter({ hasText: 'outubro de 2026' });
  await expect(october).toContainText('Sem fatura nem extrato');
  await expect(october).not.toContainText('R$');
  await historyPeriod.getByRole('button', { name: 'Todo o período' }).click();
  await expect(historyPeriod.getByLabel('De')).toHaveValue('2026-11');
  await expect(historyRows).toHaveCount(3);
  const november = historyRows.filter({ hasText: 'novembro de 2026' });
  await expect(november).toContainText('Sem fatura aceita');
  await expect(november).toContainText('R$ 732,00');
  await expect(november).toContainText('Parcial: sem fatura aceita neste mês.');
  await expect(november).toContainText('R$ 5.000,00');
  await expect(november).toContainText('R$ 4.268,00');
  const december = historyRows.filter({ hasText: 'dezembro de 2026' });
  for (const amount of ['R$ 412,00', 'R$ 89,90', 'R$ 501,90', 'R$ 20,00', '-R$ 481,90']) {
    await expect(december).toContainText(amount);
  }
  await expect(december).not.toContainText('Parcial');

  // The latest month is summarized; the reclassified card merchant and its refund
  // (100.00 - 20.00) share a category with no account row.
  await expect(page.getByRole('heading', { name: 'Resumo de dezembro de 2026' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Gasto total do mês', exact: true }))
    .toContainText('R$ 501,90');
  await expect(page.getByRole('region', { name: 'Saldo do mês', exact: true }))
    .toContainText('-R$ 481,90');
  const historyCategories = page.getByRole('region', { name: 'Por categoria (cartões e conta)' });
  await expect(historyCategories.locator('.amount-row')
    .filter({ hasText: 'Investimentos sintéticos' })).toContainText('R$ 80,00');

  // November has no bill: its summary is account-only and says so.
  await page.getByRole('button', { name: 'Resumo de novembro de 2026' }).click();
  await expect(page.getByRole('region', { name: 'Entradas do mês', exact: true }))
    .toContainText('R$ 5.000,00');
  await expect(historyCategories.locator('.amount-row')).toHaveText(['Sem categoriaR$ 732,00']);
  await expect(page.getByRole('region', { name: 'Por cartão', exact: true }))
    .toContainText('Sem fatura aceita neste mês.');

  // Category series across the window. "Investimentos sintéticos" holds the Mercado
  // Exemplo card rows (December bill: 100.00 - 20.00 refund = 80.00) and the CDB
  // application, a transfer, so the account adds nothing: Nov 0.00, Dec 80.00.
  await historyPeriod.getByRole('combobox', { name: 'Categoria' })
    .selectOption({ label: 'Investimentos sintéticos' });
  await expect(page.getByRole('heading', { name: 'Evolução dos gastos: Investimentos sintéticos' }))
    .toBeVisible();
  await expect(historyTable.getByRole('columnheader'))
    .toHaveText(['Mês', 'Cartões', 'Despesas da conta', 'Total da categoria']);
  const categoryNov = historyRows.filter({ hasText: 'novembro de 2026' });
  await expect(categoryNov.getByRole('cell')).toHaveText(['Sem fatura aceita', 'R$ 0,00', /^R\$\s0,00/]);
  const categoryDec = historyRows.filter({ hasText: 'dezembro de 2026' });
  await expect(categoryDec.getByRole('cell')).toHaveText(['R$ 80,00', 'R$ 0,00', 'R$ 80,00']);

  // Account-only, uncategorized: every November expense (732.00) and the December pharmacy
  // purchase (89.90); the 432.00 debit of December pays the bill and does not count.
  await historyPeriod.getByRole('combobox', { name: 'Origem' }).selectOption({ label: 'Só conta' });
  await historyPeriod.getByRole('combobox', { name: 'Categoria' })
    .selectOption({ label: 'Sem categoria' });
  await expect(historyTable.getByRole('columnheader')).toHaveText(['Mês', 'Despesas da conta']);
  await expect(categoryNov.getByRole('cell')).toHaveText(['R$ 732,00']);
  await expect(categoryDec.getByRole('cell')).toHaveText(['R$ 89,90']);

  // Card-only, all categories: the December bill (412.00); November has none.
  await historyPeriod.getByRole('combobox', { name: 'Origem' }).selectOption({ label: 'Só cartões' });
  await historyPeriod.getByRole('combobox', { name: 'Categoria' })
    .selectOption({ label: 'Todas as categorias' });
  await expect(historyTable.getByRole('columnheader')).toHaveText(['Mês', 'Cartões']);
  await expect(categoryNov.getByRole('cell')).toHaveText(['Sem fatura aceita']);
  await expect(categoryDec.getByRole('cell')).toHaveText(['R$ 412,00']);
  await historyPeriod.getByRole('combobox', { name: 'Origem' })
    .selectOption({ label: 'Cartões e conta' });

  // Account expenses open the statement of that posting month.
  await november.getByRole('button', { name: /^Despesas da conta em novembro de 2026/ }).click();
  await expect(page.getByLabel('Mês do lançamento')).toHaveValue('2026-11');
  await expect(page.getByRole('region', { name: 'Saídas', exact: true })).toContainText('R$ 732,00');
});
