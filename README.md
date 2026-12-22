# Invest

Plataforma pessoal, a correr só no teu computador, que lê os CSV e PDF da Trading 212 e mostra
o que tens, como cresce, quanto rende e o que tens de declarar no IRS.

> **Este repositório é público.** Os teus dados ficam em `data/`, e o `.gitignore` bloqueia `data/`,
> `*.csv`, `*.pdf`, `*.xlsx` e `*.db`. O hook em `scripts/pre-commit` recusa o commit se algum escapar.
> Ainda assim, faz sentido tornar o repositório privado.

## Instalar no WSL

Precisas de Python 3.10 ou mais recente.

```bash
git clone https://github.com/ricardodomingues10/invest.git && cd invest
./scripts/setup.sh
./scripts/run.sh demo     # carteira fictícia, para experimentar
./scripts/run.sh          # a tua carteira
```

Abre <http://localhost:8212> no Windows.

## Que ficheiros importar

| Fonte | Para que serve |
|---|---|
| **CSV do histórico**, um por ano | fonte principal: todos os movimentos da conta Invest, com desdobramentos explícitos |
| **Extrato de atividade (PDF)** | confirma o CSV linha a linha; imposto retido com mais precisão; juros da conta CFD |
| **Extrato anual (PDF)**, um por ano | totais oficiais, países para o quadro 8A, resultado dos CFD, posições no fim do ano |

O ideal é ter as três. Podem sobrepor-se: em cada dia vale o CSV, depois o extrato de atividade, depois o anual, e o que uma
fonte tem a mais completa a outra. Documentos mostra, ano a ano, o que está confirmado e o que falta.
Pela consola: `./scripts/run.sh importar extrato.pdf historico.csv`.

Cada PDF é verificado ao ser lido: a soma das linhas tem de dar os totais que o próprio extrato indica. Se não der, a página
Documentos avisa. Nesse caso, gera a estrutura anonimizada, revê-a e usa-a para pedir o ajuste:

```bash
./scripts/run.sh diagnostico extrato.pdf > diagnostico.txt
```

## O que faz

| Secção | Conteúdo |
|---|---|
| Painel | valor, origem do ganho, evolução, comparação com o índice, sinais, dividendos, resumo anual |
| Carteira | posições com XIRR, retorno total, lotes e dividendos por título |
| Dividendos | mapa mensal, projeção a 12 meses, crescimento por ação, retenções por país |
| Análise | repartição, concentração, «e se fosse só o índice?», escada fiscal dos lotes, balanço das vendas, custos |
| Planear | distribuição do próximo reforço, objetivo de dividendos, simulador fiscal de venda |
| IRS | Anexo J (8A, 9.2A e 9.2B) pronto a copiar, imposto estimado, comparação com englobamento, lista de verificação |
| Documentos | importação, conferência PDF/CSV, períodos em falta, cotações |

## Regras de cálculo

- **FIFO** por título; o valor de compra e o de venda vão sem comissões, que entram em «despesas e encargos».
- **Exclusão por tempo** (art. 43.º, n.º 5 do CIRS): 10% com mais de 2 anos, 20% a partir de 5, 30% a partir de 8,
  em vendas desde 29/06/2024.
- **Crédito de imposto**: o menor entre o retido, a taxa do tratado e 28%.
- **Câmbio**: o que a Trading 212 aplicou a cada movimento. Nas cotações, a taxa de referência do BCE.
- **Desdobramentos e trocas de títulos**: os PDF não os listam. São deduzidos das quantidades que os extratos indicam e
  ficam escritos em Documentos, para os confirmares.
- **CFD**: resultado líquido do ano no quadro 9.2B (G30), somado ao saldo das ações na estimativa (art. 72.º, n.º 1, al. c).
- **XIRR** é o retorno anual do teu dinheiro, com as datas das compras; **TWR** é o da carteira, sem o efeito dos reforços.

## A confirmar por ti antes de entregar o IRS

Isto é um apoio ao preenchimento e não substitui um contabilista certificado.

- `invest/tax_tables.json` tem escalões, países e taxas dos tratados. Os escalões de 2025 e 2026 foram verificados em fontes
  publicadas. Os de 2023 e 2024 e as taxas dos tratados **não foram confirmados na fonte oficial**.
- Código da venda de ETF: há guias que indicam G20, G01 ou G90. Muda-se em IRS, Opções fiscais.
- País da contraparte: 196 (Chipre) ou 276 (Alemanha), conforme a entidade que te servia. Está no extrato.
- *Manufactured payments* (ações emprestadas) e empresas portuguesas têm avisos próprios.
- O adicional de solidariedade e os rendimentos de outras corretoras não entram nas contas.

## Privacidade e segurança

O servidor só escuta em `127.0.0.1`, valida o cabeçalho `Host`, exige um cabeçalho próprio em todas as escritas e usa uma CSP
sem scripts externos. Só há ligações à Internet quando carregas em «Atualizar cotações»: Yahoo Finance recebe símbolos,
o BCE nada recebe. Os PDF importados ficam guardados em `data/originais/`, para serem relidos quando o leitor melhora; remover o
documento apaga a cópia. Nada disto é cifrado: protege o disco (BitLocker) e as cópias de segurança de `data/`.

## Desenvolvimento

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest
```

`parsers/` lê ficheiros, `ledger.py` consolida as fontes, `lots.py` faz o FIFO, `portfolio.py` a análise, `tax.py` o IRS,
`prices.py` as cotações, `app.py` a API e `static/` a interface (sem *build*).
Inclui [Apache ECharts](https://echarts.apache.org) (Apache-2.0) e Public Sans (OFL-1.1).
