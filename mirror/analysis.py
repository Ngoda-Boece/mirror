"""Analyse statistique des résultats simulés : incertitude, comparaison, robustesse, sensibilité.

Toutes les quantités ici décrivent la distribution des résultats DU MODÈLE sous ses
hypothèses ; elles ne mesurent pas l'erreur du modèle par rapport au monde réel.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from .config import ExperimentConfig, ScenarioSpec
from .experiment import run_experiment

Z95 = 1.959964


def cvar(x: np.ndarray, alpha: float = 0.05) -> float:
    """Moyenne des alpha % pires résultats (Conditional Value at Risk inférieure)."""
    x = np.sort(np.asarray(x, dtype=float))
    k = max(1, int(np.ceil(alpha * len(x))))
    return float(x[:k].mean())


def summarize(df: pd.DataFrame, fill_target: float) -> pd.DataFrame:
    def agg(g: pd.DataFrame) -> pd.Series:
        p = g["profit"].to_numpy()
        n = len(p)
        se = p.std(ddof=1) / np.sqrt(n) if n > 1 else np.nan
        return pd.Series({
            "n": n,
            "profit_moyen": p.mean(),
            "ic95_bas": p.mean() - Z95 * se,
            "ic95_haut": p.mean() + Z95 * se,
            "profit_ecart_type": p.std(ddof=1) if n > 1 else 0.0,
            "profit_p5": np.percentile(p, 5),
            "profit_p50": np.percentile(p, 50),
            "profit_p95": np.percentile(p, 95),
            "cvar5": cvar(p),
            "taux_service_moyen": g["fill_rate"].mean(),
            "taux_service_p5": np.percentile(g["fill_rate"], 5),
            "proba_service_sous_cible": (g["fill_rate"] < fill_target).mean(),
            "ventes_perdues_moy": g["lost_units"].mean(),
            "jours_rupture_moy": g["stockout_days"].mean(),
            "stock_moyen_valeur": g["avg_inventory_value"].mean(),
            "commandes_moy": g["n_orders"].mean(),
        })
    return (df.groupby(["scenario", "policy"], sort=False).apply(agg, include_groups=False)
            .reset_index())


def paired_vs_baseline(df: pd.DataFrame, baseline: str) -> pd.DataFrame:
    """Différences appariées (même monde n) par rapport à la politique de référence."""
    out = []
    for scen, g in df.groupby("scenario", sort=False):
        piv = g.pivot(index="world", columns="policy", values="profit")
        fill = g.pivot(index="world", columns="policy", values="fill_rate")
        if baseline not in piv:
            continue
        for pol in piv.columns:
            d = (piv[pol] - piv[baseline]).to_numpy()
            n = len(d)
            se = d.std(ddof=1) / np.sqrt(n) if n > 1 else np.nan
            out.append({
                "scenario": scen, "policy": pol,
                "delta_profit_moyen": d.mean(),
                "delta_ic95_bas": d.mean() - Z95 * se,
                "delta_ic95_haut": d.mean() + Z95 * se,
                "proba_meilleur": (d > 0).mean(),
                "delta_service_moyen": (fill[pol] - fill[baseline]).mean(),
            })
    return pd.DataFrame(out)


def recommend(summary: pd.DataFrame, paired: pd.DataFrame, scenario: str,
              fill_target: float, baseline: str) -> dict:
    """Règle de décision explicite (MODEL.md §5) :
    1. politiques éligibles = taux de service moyen >= cible ;
    2. parmi elles, profit moyen simulé maximal ;
    3. l'amélioration n'est déclarée « significative » que si l'IC95 apparié
       de la différence avec la référence est entièrement > 0.
    """
    s = summary[summary["scenario"] == scenario].copy()
    eligible = s[s["taux_service_moyen"] >= fill_target]
    if eligible.empty:
        best = s.sort_values("taux_service_moyen", ascending=False).iloc[0]
        reason = "aucune politique n'atteint la cible de service : on retient le meilleur service"
    else:
        best = eligible.sort_values("profit_moyen", ascending=False).iloc[0]
        reason = "profit moyen simulé maximal parmi les politiques atteignant la cible de service"
    pr = paired[(paired["scenario"] == scenario) & (paired["policy"] == best["policy"])]
    pr = pr.iloc[0] if len(pr) else None
    return {
        "policy": best["policy"],
        "reason": reason,
        "n_eligible": int(len(eligible)),
        "profit_moyen": float(best["profit_moyen"]),
        "taux_service_moyen": float(best["taux_service_moyen"]),
        "delta_vs_baseline": None if pr is None else float(pr["delta_profit_moyen"]),
        "delta_ic95": None if pr is None else (float(pr["delta_ic95_bas"]), float(pr["delta_ic95_haut"])),
        "proba_meilleur": None if pr is None else float(pr["proba_meilleur"]),
        "significatif": bool(pr is not None and best["policy"] != baseline and pr["delta_ic95_bas"] > 0),
    }


def robustness(summary: pd.DataFrame, policies: list[str]) -> pd.DataFrame:
    """Regret par scénario : écart au meilleur profit moyen parmi les politiques testées."""
    s = summary[summary["policy"].isin(policies)].copy()
    s["meilleur_du_scenario"] = s.groupby("scenario")["profit_moyen"].transform("max")
    s["regret"] = s["meilleur_du_scenario"] - s["profit_moyen"]
    return s


SENSITIVITY_PARAMS = {
    # paramètre -> (champ de ScenarioSpec, niveaux bas/haut, libellé)
    "demande moyenne": ("demand_multiplier", (0.8, 1.2)),
    "volatilité de la demande": ("dispersion_multiplier", (0.5, 2.0)),
    "délais fournisseur": ("lead_time_multiplier", (0.7, 1.5)),
    "coût d'achat": ("unit_cost_multiplier", (0.9, 1.2)),
    "prix de vente": ("price_multiplier", (0.9, 1.1)),
    "coût de possession": ("holding_multiplier", (0.5, 2.0)),
    "coût de commande": ("order_cost_multiplier", (0.5, 2.0)),
}


def sensitivity_config(cfg: ExperimentConfig, policies: list[str], n_scenarios: int) -> ExperimentConfig:
    """Analyse « un facteur à la fois » : chaque paramètre RÉEL est déplacé alors que les
    politiques restent calculées sur les hypothèses de planification (question : que se
    passe-t-il si nos estimations sont fausses ?)."""
    scens = [ScenarioSpec("sensibilité: nominal")]
    for label, (fieldname, levels) in SENSITIVITY_PARAMS.items():
        for lvl in levels:
            scens.append(replace(ScenarioSpec(f"sensibilité: {label} x{lvl}"), **{fieldname: lvl}))
    return replace(cfg, name=f"{cfg.name} — sensibilité", scenarios=scens, n_scenarios=n_scenarios,
                   policies=[cfg.policy(p) for p in policies])


def sensitivity_table(df: pd.DataFrame, baseline: str, recommended: str) -> pd.DataFrame:
    """Profit moyen par niveau + écart (recommandée - référence) apparié."""
    nominal = df[df["scenario"] == "sensibilité: nominal"].groupby("policy")["profit"].mean()
    rows = []
    for label, (_, levels) in SENSITIVITY_PARAMS.items():
        for lvl in levels:
            g = df[df["scenario"] == f"sensibilité: {label} x{lvl}"]
            piv = g.pivot(index="world", columns="policy", values="profit")
            d = piv[recommended] - piv[baseline]
            rows.append({
                "paramètre": label, "multiplicateur": lvl,
                "profit recommandée": piv[recommended].mean(),
                "variation vs nominal (recommandée)": piv[recommended].mean() - nominal[recommended],
                "profit référence": piv[baseline].mean(),
                "écart recommandée - référence": d.mean(),
                "IC95 écart bas": d.mean() - Z95 * d.std(ddof=1) / np.sqrt(len(d)),
                "IC95 écart haut": d.mean() + Z95 * d.std(ddof=1) / np.sqrt(len(d)),
                "proba recommandée meilleure": (d > 0).mean(),
            })
    return pd.DataFrame(rows)


def run_sensitivity(cfg: ExperimentConfig, baseline: str, recommended: str, n_scenarios: int = 300):
    pols = [baseline] if baseline == recommended else [baseline, recommended]
    scfg = sensitivity_config(cfg, pols, n_scenarios)
    df = run_experiment(scfg)
    return scfg, df, sensitivity_table(df, baseline, recommended)
