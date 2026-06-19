"""
Camada CÉREBRO — aplica os gates do ENGINE de avaliação da B3 e o radar de
colapso sobre o histórico anual de uma empresa (saída do CVMParser).

Entrada: DataFrame com 1 linha por ano (ascendente) e as colunas do parser:
revenue, ebit, dna, net_income, fco, capex, fcf, net_debt, gross_debt, cash,
equity, intangible, tangible_equity, receivables, inventory, financial_result,
dividends_paid.

O que é computável da CVM estruturada: gate ZERO (caixa), gate mestre (ROIC vs
WACC), dívida (DL/EBITDA), margem, e os sinais de radar 1 (caixa≠lucro),
2 (capital de giro), 3 (dívida disfarçada — parcial) e 5 (patrimônio podre).
Os sinais 4 (lucro de papel via notas) e 6 (governança) exigem as notas
explicativas (FNET) e ficam marcados como NÃO VERIFICADOS.
"""

import math

TAX = 0.34                 # IRPJ+CSLL p/ NOPAT
CONV_MIN = 0.8             # conversão FCO÷lucro mínima
CUM_CASH_MIN = 0.5         # Σ FCF ÷ Σ lucro mínima no ciclo
WC_TOL = 0.05             # folga de crescimento capital de giro vs receita
INT_COV_MIN = 1.5          # cobertura de juros mínima
MARGIN_MIN = 0.05          # margem líquida mínima


def _f(row, col):
    """Valor float seguro de uma coluna da linha."""
    try:
        v = float(row[col])
        return 0.0 if math.isnan(v) else v
    except (KeyError, TypeError, ValueError):
        return 0.0


def _safe_div(a, b):
    return a / b if b not in (0, 0.0) else float("nan")


def compute_metrics(history):
    """Calcula métricas do último ano + agregados de ciclo."""
    h = history.sort_values("DT_FIM_EXERC").reset_index(drop=True)
    last = h.iloc[-1]
    prev = h.iloc[-2] if len(h) >= 2 else None
    window = h.tail(5)

    ebit = _f(last, "ebit")
    dna = _f(last, "dna")
    ebitda = ebit + dna
    net_debt = _f(last, "net_debt")
    revenue = _f(last, "revenue")
    net_income = _f(last, "net_income")
    equity = _f(last, "equity")
    fin_result = _f(last, "financial_result")
    fcf_last = _f(last, "fcf")

    # Conversão FCO÷lucro: média nos anos com lucro > 0
    convs = []
    for _, r in window.iterrows():
        ni = _f(r, "net_income")
        if ni > 0:
            convs.append(_f(r, "fco") / ni)
    conv_avg = sum(convs) / len(convs) if convs else float("nan")

    # Teste cumulativo do ciclo: Σ FCF vs Σ lucro
    sum_ni = sum(_f(r, "net_income") for _, r in window.iterrows())
    sum_fcf = sum(_f(r, "fcf") for _, r in window.iterrows())
    cumulative_cash_ratio = _safe_div(sum_fcf, sum_ni)

    # Capital de giro vs receita (último ano vs anterior)
    wc_last = _f(last, "receivables") + _f(last, "inventory")
    if prev is not None:
        wc_prev = _f(prev, "receivables") + _f(prev, "inventory")
        rev_prev = _f(prev, "revenue")
        wc_growth = _safe_div(wc_last - wc_prev, wc_prev)
        rev_growth = _safe_div(revenue - rev_prev, rev_prev)
        wc_vs_revenue = wc_growth - rev_growth
    else:
        wc_vs_revenue = float("nan")

    interest_coverage = _safe_div(ebit, abs(fin_result)) if fin_result < 0 else float("inf")

    return {
        "denom": last.get("DENOM_CIA"),
        "date": last.get("DT_FIM_EXERC"),
        "revenue": revenue,
        "net_income": net_income,
        "ebitda": ebitda,
        "dl_ebitda": _safe_div(net_debt, ebitda),
        "net_margin": _safe_div(net_income, revenue),
        "roic": _safe_div(ebit * (1 - TAX), equity + net_debt),
        "fcf": fcf_last,
        "fco_ni_conversion": _safe_div(_f(last, "fco"), net_income),
        "fco_ni_conversion_avg": conv_avg,
        "sum_net_income": sum_ni,
        "sum_fcf": sum_fcf,
        "cumulative_cash_ratio": cumulative_cash_ratio,
        "tangible_equity": _f(last, "tangible_equity"),
        "intangible": _f(last, "intangible"),
        "interest_coverage": interest_coverage,
        "wc_vs_revenue": wc_vs_revenue,
        "net_debt": net_debt,
        "net_debt_trend": net_debt - _f(h.iloc[0], "net_debt"),
        "dividend_fcf_coverage": _safe_div(fcf_last, abs(_f(last, "dividends_paid"))),
    }


def apply_gates(m, wacc=0.15, max_dl_ebitda=3.0):
    """Gates do ENGINE, na ordem: caixa → mestre → preço(externo) → dívida/margem."""
    conv = m["fco_ni_conversion_avg"]
    cum = m["cumulative_cash_ratio"]
    faz_caixa = (not math.isnan(cum) and cum >= CUM_CASH_MIN) and \
                (not math.isnan(conv) and conv >= CONV_MIN)
    caixa_reason = (
        f"Σ FCF/Σ lucro={cum:.2f} (mín {CUM_CASH_MIN}); "
        f"conversão FCO÷lucro média={conv:.2f} (mín {CONV_MIN})"
    )

    roic = m["roic"]
    mestre = (not math.isnan(roic)) and roic > wacc

    dl = m["dl_ebitda"]
    # caixa líquido (dl negativo) é o cenário MAIS seguro → passa; só reprova acima do teto
    divida = (not math.isnan(dl)) and dl <= max_dl_ebitda

    margem = (not math.isnan(m["net_margin"])) and m["net_margin"] >= MARGIN_MIN

    return {
        "caixa": {"pass": bool(faz_caixa), "reason": caixa_reason},
        "mestre": {"pass": bool(mestre), "reason": f"ROIC={roic:.1%} vs WACC={wacc:.1%}"},
        "divida": {"pass": bool(divida), "reason": f"DL/EBITDA={dl:.2f} (máx {max_dl_ebitda})"},
        "margem": {"pass": bool(margem), "reason": f"margem líquida={m['net_margin']:.1%} (mín {MARGIN_MIN:.0%})"},
    }


def radar(m):
    """Sinais forenses computáveis da CVM estruturada (cada um = 1 ponto)."""
    signals = []

    conv, cum = m["fco_ni_conversion_avg"], m["cumulative_cash_ratio"]
    if (not math.isnan(conv) and conv < CONV_MIN) or (not math.isnan(cum) and cum < CUM_CASH_MIN):
        signals.append(
            f"caixa ≠ lucro (conversão média {conv:.2f}; Σ FCF/Σ lucro {cum:.2f})"
        )

    wc = m["wc_vs_revenue"]
    if not math.isnan(wc) and wc > WC_TOL:
        signals.append(
            f"capital de giro (recebíveis+estoque crescendo {wc:+.0%} acima da receita)"
        )

    if not math.isnan(m["fcf"]) and m["fcf"] < 0 and m["net_debt_trend"] > 0:
        signals.append(
            "dívida disfarçada (dívida líquida subindo com FCF negativo — parcial, ver notas)"
        )

    podre = []
    if m["tangible_equity"] < 0:
        podre.append("PL tangível negativo")
    ic = m["interest_coverage"]
    if not math.isinf(ic) and not math.isnan(ic) and ic < INT_COV_MIN:
        podre.append(f"cobertura de juros {ic:.1f}x < {INT_COV_MIN}x")
    if podre:
        signals.append("patrimônio podre (" + "; ".join(podre) + ")")

    points = len(signals)
    verdict = "limpo" if points <= 1 else ("🟡 fumaça" if points <= 3 else "🔴 risco de colapso")
    return {
        "points": points,
        "verdict": verdict,
        "signals": signals,
        "nao_verificado": [
            "lucro de papel (precisa das notas: crédito tributário, fair value, equivalência)",
            "governança (troca de auditor/CFO, ressalva, partes relacionadas — FNET)",
        ],
    }


def evaluate(history, wacc=0.15, max_dl_ebitda=3.0):
    m = compute_metrics(history)
    return {"metrics": m, "gates": apply_gates(m, wacc, max_dl_ebitda), "radar": radar(m)}
