"""
Teste do CVMParser estendido — Gate ZERO (caixa) e radar do cérebro B3.

Objetivo: garantir que o parser extrai dos zips da CVM (que já são baixados)
as contas hoje ignoradas e necessárias ao ENGINE:
  - FCO (6.01), Capex (6.02.x), e o derivado FCF
  - Intangível/ágio (1.02.04) e o derivado PL tangível
  - Recebíveis (1.01.03) e estoque (1.01.04) para o radar de capital de giro
  - Resultado financeiro (3.06) como insumo de recorrente

Roda com pytest OU com `python tests/test_cvm_parser.py` (sem dependências novas).
"""

import os
import tempfile
import pandas as pd

from etl.cvm_parser import CVMParser


STMT_COLS = [
    "CNPJ_CIA", "DT_REFER", "VERSAO", "DENOM_CIA", "CD_CVM", "GRUPO_DFP",
    "MOEDA", "ESCALA_MOEDA", "ORDEM_EXERC", "DT_INI_EXERC", "DT_FIM_EXERC",
    "CD_CONTA", "DS_CONTA", "VL_CONTA", "ST_CONTA_FIXA",
]

CNPJ = "00.000.000/0001-00"
DENOM = "TESTE SA"
CDCVM = 99999
FIM = "2024-12-31"
INI = "2024-01-01"


def _row(cd_conta, ds_conta, vl, periodo=True):
    return {
        "CNPJ_CIA": CNPJ, "DT_REFER": FIM, "VERSAO": 1, "DENOM_CIA": DENOM,
        "CD_CVM": CDCVM, "GRUPO_DFP": "DF Consolidado - Teste",
        "MOEDA": "REAL", "ESCALA_MOEDA": "MIL", "ORDEM_EXERC": "ÚLTIMO",
        "DT_INI_EXERC": INI if periodo else "", "DT_FIM_EXERC": FIM,
        "CD_CONTA": cd_conta, "DS_CONTA": ds_conta, "VL_CONTA": vl,
        "ST_CONTA_FIXA": "S",
    }


def _build_cvm_fixture(base_dir):
    year_dir = os.path.join(base_dir, "dfp_cia_aberta_2024")
    os.makedirs(year_dir, exist_ok=True)

    def write(suffix, rows, cols=STMT_COLS):
        df = pd.DataFrame(rows, columns=cols)
        path = os.path.join(year_dir, f"dfp_cia_aberta_{suffix}_2024.csv")
        df.to_csv(path, sep=";", index=False, encoding="ISO-8859-1")

    # DRE (em MIL → ×1000)
    write("DRE_con", [
        _row("3.01", "Receita de Venda de Bens e/ou Serviços", 1000),
        _row("3.05", "Resultado Antes do Resultado Financeiro e dos Tributos", 200),
        _row("3.06", "Resultado Financeiro", -50),
        _row("3.11", "Lucro/Prejuízo Consolidado do Período", 100),
        _row("3.11.01", "Atribuído a Sócios da Empresa Controladora", 80),
        _row("3.99.01.01", "ON", 0.08),
    ])

    # BPA (ponto no tempo, sem DT_INI)
    write("BPA_con", [
        _row("1", "Ativo Total", 5000, periodo=False),
        _row("1.01", "Ativo Circulante", 1500, periodo=False),  # NÃO é caixa
        _row("1.01.01", "Caixa e Equivalentes de Caixa", 700, periodo=False),
        _row("1.01.02", "Aplicações Financeiras", 100, periodo=False),
        _row("1.01.03", "Contas a Receber", 400, periodo=False),
        _row("1.01.04", "Estoques", 300, periodo=False),
        _row("1.02.04", "Intangível", 600, periodo=False),
    ])

    # BPP — com contas-filhas (como na CVM real) p/ garantir que não há dupla contagem
    write("BPP_con", [
        _row("2.01.04", "Empréstimos e Financiamentos", 200, periodo=False),
        _row("2.01.04.01", "Em Moeda Nacional", 120, periodo=False),
        _row("2.01.04.03", "Financiamento por Arrendamento", 80, periodo=False),
        _row("2.02.01", "Empréstimos e Financiamentos", 800, periodo=False),
        _row("2.02.01.01", "Em Moeda Nacional", 500, periodo=False),
        _row("2.02.01.03", "Financiamento por Arrendamento", 300, periodo=False),
        _row("2.03", "Patrimônio Líquido Consolidado", 2000, periodo=False),
    ])

    # DFC (método indireto) — labels variados como no mundo real (WEG/Energisa/CPFL)
    write("DFC_MI_con", [
        _row("6.01", "Caixa Líquido Atividades Operacionais", 500),
        _row("6.01.01", "Depreciação e amortização", 150),  # add-back de D&A
        _row("6.02", "Caixa Líquido Atividades de Investimento", -7400),
        _row("6.02.01", "Imobilizado", -250),                                          # WEG: substantivo puro
        _row("6.02.02", "Adições de ativo contratual", -120),                          # CPFL: "contratual" != "contrato"
        _row("6.02.03", "Aplicações no imobilizado, intangível e ativo contratual", -80),  # Energisa
        _row("6.02.04", "Aquisição de empresa - combinação de negócio", -2000),        # M&A: EXCLUIR
        _row("6.02.05", "Alienação de bens do imobilizado", 30),                        # venda: EXCLUIR
        _row("6.02.06", "Aplicações financeiras", -5000),                              # tesouraria: EXCLUIR
        _row("6.03.05", "Dividendos pagos", -30),
    ])

    # Composição de capital (nº de ações)
    cap_cols = [
        "CNPJ_CIA", "DT_REFER", "VERSAO", "DENOM_CIA", "CD_CVM",
        "QT_ACAO_TOTAL_CAP_INTEGR", "QT_ACAO_TOTAL_TESOURO",
    ]
    cap = pd.DataFrame([{
        "CNPJ_CIA": CNPJ, "DT_REFER": FIM, "VERSAO": 1, "DENOM_CIA": DENOM,
        "CD_CVM": CDCVM, "QT_ACAO_TOTAL_CAP_INTEGR": 1000, "QT_ACAO_TOTAL_TESOURO": 0,
    }], columns=cap_cols)
    cap.to_csv(
        os.path.join(year_dir, "dfp_cia_aberta_composicao_capital_2024.csv"),
        sep=";", index=False, encoding="ISO-8859-1",
    )


def _parse_fixture():
    tmp = tempfile.mkdtemp(prefix="cvm_test_")
    _build_cvm_fixture(tmp)
    parser = CVMParser(data_dir=tmp)
    df = parser.parse_financials(2024, "DFP")
    assert not df.empty, "parser não retornou linhas"
    return df[df["CD_CVM"] == CDCVM].iloc[0]


def test_extrai_fco_capex_fcf():
    row = _parse_fixture()
    assert row["fco"] == 500_000, f"FCO esperado 500000, veio {row.get('fco')}"
    # capex = só imobilizado/intangível/contratual (250+120+80), excluindo M&A, alienação e aplicação financeira
    assert row["capex"] == -450_000, f"Capex esperado -450000, veio {row.get('capex')}"
    assert row["fcf"] == 50_000, f"FCF esperado 50000 (FCO+Capex), veio {row.get('fcf')}"


def test_extrai_intangivel_e_pl_tangivel():
    row = _parse_fixture()
    assert row["intangible"] == 600_000, f"intangível esperado 600000, veio {row.get('intangible')}"
    assert row["tangible_equity"] == 1_400_000, (
        f"PL tangível esperado 1400000 (PL 2000000 - intangível 600000), veio {row.get('tangible_equity')}"
    )


def test_extrai_capital_de_giro():
    row = _parse_fixture()
    assert row["receivables"] == 400_000, f"recebíveis esperado 400000, veio {row.get('receivables')}"
    assert row["inventory"] == 300_000, f"estoque esperado 300000, veio {row.get('inventory')}"


def test_extrai_resultado_financeiro():
    row = _parse_fixture()
    assert row["financial_result"] == -50_000, (
        f"resultado financeiro esperado -50000, veio {row.get('financial_result')}"
    )


def test_cash_usa_caixa_e_aplicacoes_nao_ativo_circulante():
    row = _parse_fixture()
    # cash = caixa e equivalentes (1.01.01) + aplicações financeiras CP (1.01.02),
    # NÃO o ativo circulante (1.01 = 1.500.000)
    assert row["cash"] == 800_000, f"cash esperado 800000 (700+100), veio {row.get('cash')}"
    assert row["net_debt"] == 200_000, (
        f"net_debt esperado 200000 (dívida 1000000 - caixa 800000), veio {row.get('net_debt')}"
    )


def test_extrai_dna():
    row = _parse_fixture()
    assert row["dna"] == 150_000, f"D&A esperado 150000, veio {row.get('dna')}"


def test_divida_nao_duplica_pai_e_filhas():
    row = _parse_fixture()
    # usa só a conta-pai (2.01.04/2.02.01); somar as filhas dobraria a dívida
    assert row["debt_cp"] == 200_000, f"debt_cp esperado 200000, veio {row.get('debt_cp')}"
    assert row["debt_lp"] == 800_000, f"debt_lp esperado 800000, veio {row.get('debt_lp')}"
    assert row["gross_debt"] == 1_000_000, f"gross_debt esperado 1000000, veio {row.get('gross_debt')}"


def test_nao_quebra_metricas_existentes():
    row = _parse_fixture()
    assert row["revenue"] == 1_000_000
    assert row["ebit"] == 200_000
    assert row["equity"] == 2_000_000
    assert row["gross_debt"] == 1_000_000


if __name__ == "__main__":
    tests = [
        test_extrai_fco_capex_fcf,
        test_extrai_intangivel_e_pl_tangivel,
        test_extrai_capital_de_giro,
        test_extrai_resultado_financeiro,
        test_cash_usa_caixa_e_aplicacoes_nao_ativo_circulante,
        test_extrai_dna,
        test_divida_nao_duplica_pai_e_filhas,
        test_nao_quebra_metricas_existentes,
    ]
    falhas = 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except Exception as e:
            falhas += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests) - falhas}/{len(tests)} passaram")
    raise SystemExit(1 if falhas else 0)
