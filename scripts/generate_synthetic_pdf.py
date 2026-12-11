"""Artificial layout exercise; contains no real customer data or bank branding."""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

root = Path(__file__).resolve().parents[1]
path = root / "backend/tests/fixtures/synthetic/layout-exercise.pdf"
pdf = Canvas(str(path), pagesize=A4, invariant=1)
pdf.setTitle("SYNTHETIC layout exercise - not a bank statement")


def block(x, y, lines):
    text = pdf.beginText(x, y)
    text.setFont("Helvetica", 9)
    text.setLeading(16)
    for line in lines:
        text.textLine(line)
    pdf.drawText(text)


block(35, 800, ["SYNTHETIC TEST DATA - NOT A REAL BILL", "Vencimento: 05/12/2026",
                "Saldo anterior: 100,00   Pagamento: 80,00", "Total da fatura: 432,00"])
block(35, 680, ["Ana Exemplo (final 1001)", "DATA ESTABELECIMENTO VALOR R$",
                "03/11 Mercado Exemplo 100,00", "04/11 Transporte Exemplo 60,00",
                "01/10 Loja Exemplo 02/03 30,00", "01/10 Loja Exemplo 02/03 30,00",
                "Continua na proxima pagina..."])
block(310, 680, ["Compras parceladas - proximas faturas", "Total futuro: 99,00",
                 "SIMULACAO DE FINANCIAMENTO", "Valor da oferta: 500,00",
                 "Estes valores nao sao gastos atuais."])
pdf.showPage()
block(35, 800, ["SYNTHETIC TEST DATA - CONTINUATION"])
block(35, 720, ["Lancamentos: continuacao", "10/11 Estorno Mercado Exemplo -20,00",
                "Lancamentos no cartao (final 1001): 200,00"])
block(310, 720, ["Lancamentos internacionais", "Bruno Exemplo (final 2002)",
                 "12/11 Servico Internacional Exemplo 200,00",
                 "Valor original: 40,00 USD", "Dolar de conversao: R$ 5,00",
                 "Repasse de IOF: 7,00", "Total internacional: 207,00",
                 "28/11 Tarifa da conta 5,00", "Total lancamentos atuais: 412,00"])
pdf.save()
print(path)
