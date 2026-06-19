"""
Teste da camada CÉREBRO — aplica os gates do ENGINE e o radar de colapso
sobre o histórico anual vindo do CVMParser.

Roda com pytest OU com `python tests/test_cerebro.py`.
"""

import pandas as pd
from analysis.cerebro import evaluate


def _hist(rows):
    """rows: lista de dicts por ano (ascendente). Completa colunas faltantes."""
    df = pd.DataFrame(rows)
    df["DT_FIM_EXERC"] = [f"{2022 + i}-12-31" for i in range(len(df))]
    df["CD_CVM"] = 1
    df["DENOM_CIA"] = "TESTE SA"
    # fcf e tangible_equity são derivados no parser; replico aqui
    if "fcf" not in df:
        df["fcf"] = df["fco"] + df["capex"]
    if "tangible_equity" not in df:
        df["tangible_equity"] = df["equity"] - df["intangible"]
    return df


SAUDAVEL = _hist([
    dict(revenue=1000, ebit=200, dna=50, net_income=150, fco=180, capex=-60,
         net_debt=200, gross_debt=300, cash=100, equity=800, intangible=100,
         receivables=100, inventory=50, financial_result=-20, dividends_paid=-50),
    dict(revenue=1100, ebit=220, dna=55, net_income=165, fco=200, capex=-65,
         net_debt=180, gross_debt=300, cash=120, equity=850, intangible=100,
         receivables=105, inventory=52, financial_result=-18, dividends_paid=-55),
    dict(revenue=1200, ebit=240, dna=60, net_income=180, fco=220, capex=-70,
         net_debt=150, gross_debt=270, cash=120, equity=900, intangible=100,
         receivables=110, inventory=55, financial_result=-16, dividends_paid=-60),
])

FUMACA = _hist([
    dict(revenue=1000, ebit=100, dna=30, net_income=80, fco=40, capex=-90,
         net_debt=400, gross_debt=450, cash=50, equity=200, intangible=350,
         receivables=150, inventory=80, financial_result=-70, dividends_paid=-40),
    dict(revenue=1050, ebit=95, dna=30, net_income=85, fco=35, capex=-100,
         net_debt=480, gross_debt=530, cash=50, equity=190, intangible=350,
         receivables=200, inventory=110, financial_result=-72, dividends_paid=-42),
    dict(revenue=1080, ebit=90, dna=30, net_income=88, fco=30, capex=-110,
         net_debt=560, gross_debt=610, cash=50, equity=180, intangible=350,
         receivables=260, inventory=140, financial_result=-75, dividends_paid=-45),
])


def test_saudavel_passa_todos_os_gates():
    res = evaluate(SAUDAVEL, wacc=0.12, max_dl_ebitda=3.0)
    g = res["gates"]
    assert g["caixa"]["pass"] is True, g["caixa"]
    assert g["mestre"]["pass"] is True, g["mestre"]   # ROIC ~15% > WACC 12%
    assert g["divida"]["pass"] is True, g["divida"]    # DL/EBITDA 0.5
    assert g["margem"]["pass"] is True, g["margem"]    # margem 15%


def test_net_cash_passa_gate_divida():
    # empresa com caixa líquido (net_debt negativo) → DL/EBITDA negativo deve PASSAR
    h = _hist([
        dict(revenue=1000, ebit=200, dna=50, net_income=150, fco=180, capex=-60,
             net_debt=-100, gross_debt=50, cash=150, equity=800, intangible=100,
             receivables=100, inventory=50, financial_result=-5, dividends_paid=-50),
        dict(revenue=1100, ebit=220, dna=55, net_income=165, fco=200, capex=-65,
             net_debt=-150, gross_debt=40, cash=190, equity=850, intangible=100,
             receivables=105, inventory=52, financial_result=-4, dividends_paid=-55),
    ])
    res = evaluate(h, wacc=0.12, max_dl_ebitda=3.0)
    assert res["metrics"]["dl_ebitda"] < 0           # net cash
    assert res["gates"]["divida"]["pass"] is True, res["gates"]["divida"]


def test_saudavel_radar_limpo():
    res = evaluate(SAUDAVEL, wacc=0.12)
    assert res["radar"]["points"] == 0, res["radar"]


def test_saudavel_metricas():
    m = evaluate(SAUDAVEL, wacc=0.12)["metrics"]
    assert m["ebitda"] == 300                      # 240 + 60
    assert abs(m["dl_ebitda"] - 0.5) < 1e-6        # 150 / 300
    assert abs(m["net_margin"] - 0.15) < 1e-6      # 180 / 1200
    assert m["fcf"] == 150                          # 220 - 70
    assert abs(m["interest_coverage"] - 15.0) < 1e-6  # 240 / 16


def test_fumaca_reprova_gate_caixa():
    res = evaluate(FUMACA, wacc=0.15)
    assert res["gates"]["caixa"]["pass"] is False, res["gates"]["caixa"]
    assert res["gates"]["mestre"]["pass"] is False   # ROIC 8% < WACC 15%
    assert res["gates"]["divida"]["pass"] is False   # DL/EBITDA 4.67 > 3


def test_fumaca_radar_acende():
    res = evaluate(FUMACA, wacc=0.15)
    r = res["radar"]
    assert r["points"] >= 3, r
    sig = " ".join(r["signals"]).lower()
    assert "caixa" in sig          # caixa != lucro
    assert "giro" in sig           # capital de giro
    assert "tangível" in sig or "tangivel" in sig or "juros" in sig  # patrimônio podre


def test_fumaca_pl_tangivel_negativo_e_conversao_baixa():
    m = evaluate(FUMACA, wacc=0.15)["metrics"]
    assert m["tangible_equity"] < 0                 # 180 - 350
    assert m["fco_ni_conversion_avg"] < 0.8         # caixa não acompanha lucro
    assert m["cumulative_cash_ratio"] < 0           # Σ FCF negativo vs Σ lucro positivo


if __name__ == "__main__":
    tests = [
        test_saudavel_passa_todos_os_gates,
        test_net_cash_passa_gate_divida,
        test_saudavel_radar_limpo,
        test_saudavel_metricas,
        test_fumaca_reprova_gate_caixa,
        test_fumaca_radar_acende,
        test_fumaca_pl_tangivel_negativo_e_conversao_baixa,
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
