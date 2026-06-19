"""
Driver do CÉREBRO B3 sobre dados oficiais da CVM (DFP).

Baixa/parseia os DFPs dos últimos anos, monta o histórico por empresa e aplica
os gates do ENGINE + radar de colapso (analysis/cerebro.py). Gera relatório em
cerebro_report.md e cerebro_metrics.csv.

Uso: python run_cerebro.py [ano_inicial] [ano_final]
(padrão 2020..2024)

Limitações conscientes:
- Sem preço (P/L, P/VP, DY ficam fora — dependem do feed do Yahoo; próximo passo).
- Bancos/seguradoras ficam de fora (sem FCF; o ENGINE usa ROE vs Ke p/ eles).
- Lucro de papel e governança (radar 4 e 6) precisam das notas (FNET).
"""

import os
import sys
import urllib.request
import zipfile

import pandas as pd

from etl.cvm_parser import CVMParser
from analysis.cerebro import evaluate

DATA_DIR = "data/cvm"
BASE_URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{year}.zip"

# (rótulo, trecho do nome na CVM, setor) — setor define WACC e teto de dívida
WATCHLIST = [
    ("Petrobras", "PETROLEO BRASILEIRO", "geral"),
    ("Vale", "VALE S.A", "geral"),
    ("WEG", "WEG S", "geral"),
    ("Suzano", "SUZANO S", "geral"),
    ("Klabin", "KLABIN S", "geral"),
    ("CPFL Energia", "CPFL ENERGIA", "utility"),
    ("Energisa", "ENERGISA S", "utility"),
    ("Equatorial", "EQUATORIAL", "utility"),
    ("Copel", "COPEL", "utility"),
    ("Eletrobras/Axia", "ELETROBRAS", "utility"),
    ("Engie", "ENGIE BRASIL", "utility"),
    ("Sabesp", "SANEAMENTO BASICO", "utility"),
]

SECTOR_PARAMS = {
    "geral": dict(wacc=0.15, max_dl_ebitda=3.0),
    "utility": dict(wacc=0.13, max_dl_ebitda=4.5),
}


def ensure_year(year):
    """Baixa e extrai o DFP do ano se ainda não estiver em disco."""
    year_dir = os.path.join(DATA_DIR, f"dfp_cia_aberta_{year}")
    if os.path.isdir(year_dir) and any(f.endswith(".csv") for f in os.listdir(year_dir)):
        return True
    os.makedirs(year_dir, exist_ok=True)
    url = BASE_URL.format(year=year)
    tmp = os.path.join(DATA_DIR, f"_{year}.zip")
    print(f"  baixando {url} ...")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
            out.write(resp.read())
        with zipfile.ZipFile(tmp) as z:
            z.extractall(year_dir)
        os.remove(tmp)
        return True
    except Exception as e:
        print(f"  ! falha ao baixar {year}: {e}")
        return False


def load_history(years):
    """Parseia cada ano e concatena num único DataFrame multi-ano."""
    parser = CVMParser(data_dir=DATA_DIR)
    frames = []
    for y in years:
        if not ensure_year(y):
            continue
        df = parser.parse_financials(y, "DFP")
        if not df.empty:
            frames.append(df)
            print(f"  {y}: {len(df)} empresas")
    if not frames:
        raise SystemExit("Nenhum dado da CVM disponível.")
    return pd.concat(frames, ignore_index=True)


def pick_company(df_all, denom_sub):
    """Acha a matriz (maior receita no último ano) cujo nome contém denom_sub."""
    sub = df_all[df_all["DENOM_CIA"].str.contains(denom_sub, case=False, na=False)]
    if sub.empty:
        return None
    last_year = sub["DT_FIM_EXERC"].max()
    candidates = sub[sub["DT_FIM_EXERC"] == last_year]
    cd = candidates.loc[candidates["revenue"].idxmax(), "CD_CVM"]
    return df_all[df_all["CD_CVM"] == cd].sort_values("DT_FIM_EXERC")


def main():
    y0 = int(sys.argv[1]) if len(sys.argv) > 1 else 2020
    y1 = int(sys.argv[2]) if len(sys.argv) > 2 else 2024
    years = list(range(y0, y1 + 1))
    print(f"Carregando CVM {y0}..{y1}")
    df_all = load_history(years)

    rows, lines = [], []
    lines.append(f"# Cérebro B3 — relatório CVM ({y0}–{y1})\n")
    lines.append("Fonte: DFP oficiais da CVM. Sem preço (P/L, P/VP, DY ficam fora). "
                 "Bancos/seguradoras excluídos (sem FCF).\n")

    for label, denom_sub, sector in WATCHLIST:
        hist = pick_company(df_all, denom_sub)
        if hist is None or hist.empty:
            lines.append(f"## {label}\nNÃO ENCONTRADA na CVM ({denom_sub}).\n")
            continue
        params = SECTOR_PARAMS[sector]
        res = evaluate(hist, **params)
        m, g, r = res["metrics"], res["gates"], res["radar"]

        def mark(p):
            return "✅" if p else "❌"

        lines.append(f"## {label} — {m['denom']} ({sector}, {len(hist)} anos)\n")
        lines.append(
            f"- Gates: caixa {mark(g['caixa']['pass'])} · mestre {mark(g['mestre']['pass'])} "
            f"· dívida {mark(g['divida']['pass'])} · margem {mark(g['margem']['pass'])}\n"
            f"- ROIC {m['roic']:.1%} (WACC {params['wacc']:.0%}) · DL/EBITDA {m['dl_ebitda']:.2f} "
            f"(máx {params['max_dl_ebitda']}) · margem {m['net_margin']:.1%}\n"
            f"- FCF último R${m['fcf']/1e9:.2f}bi · conversão FCO÷lucro média {m['fco_ni_conversion_avg']:.2f} "
            f"· Σ FCF/Σ lucro {m['cumulative_cash_ratio']:.2f}\n"
            f"- PL tangível R${m['tangible_equity']/1e9:.2f}bi · cobertura juros "
            f"{m['interest_coverage'] if m['interest_coverage']!=float('inf') else '∞'}\n"
            f"- **Radar: {r['points']} ponto(s) — {r['verdict']}**"
            + (("; " + " | ".join(r["signals"])) if r["signals"] else "")
            + "\n"
        )
        rows.append({
            "empresa": label, "denom": m["denom"], "setor": sector,
            "gate_caixa": g["caixa"]["pass"], "gate_mestre": g["mestre"]["pass"],
            "gate_divida": g["divida"]["pass"], "gate_margem": g["margem"]["pass"],
            "roic": round(m["roic"], 4), "dl_ebitda": round(m["dl_ebitda"], 2),
            "net_margin": round(m["net_margin"], 4), "fcf": m["fcf"],
            "conv_fco_lucro": round(m["fco_ni_conversion_avg"], 2),
            "cumulative_cash_ratio": round(m["cumulative_cash_ratio"], 2),
            "tangible_equity": m["tangible_equity"], "radar_points": r["points"],
            "radar_signals": " | ".join(r["signals"]),
        })

    with open("cerebro_report.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    pd.DataFrame(rows).to_csv("cerebro_metrics.csv", index=False, encoding="utf-8")
    print(f"\nOK — {len(rows)} empresas. Gerados: cerebro_report.md, cerebro_metrics.csv")


if __name__ == "__main__":
    main()
