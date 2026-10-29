"""Rapport Markdown d'une analyse complète (comparaison + stress + sensibilité)."""

from __future__ import annotations

import pandas as pd

from . import DISCLAIMER


def _fmt(x, nd=0):
    return f"{x:,.{nd}f}".replace(",", " ")


def _missing(v) -> bool:
    return v is None or (isinstance(v, float) and v != v)


def _cell(v) -> str:
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join("—" if _missing(v) else _cell(v) for v in r.tolist()) + " |")
    return "\n".join(lines)


def build_report(*, dataset_hash, estimation: pd.DataFrame, truth: dict | None, policy_tab: pd.DataFrame,
                 main, stress_summary: pd.DataFrame, stress_ids, sens_table: pd.DataFrame, sens_id,
                 validation: list[dict], repro: dict | None) -> str:
    cfg, rec = main.cfg, main.recommendation
    ref = cfg.scenarios[0].name
    s = main.summary
    p = main.paired
    out = [f"# Exemple d'analyse MIRROR\n", f"> **Avertissement.** {DISCLAIMER}\n",
           "Ce rapport a été généré automatiquement par `python -m mirror demo`. Tous les chiffres "
           "ci-dessous proviennent de cette exécution.\n",
           "## 1. Données observées (fictives)\n",
           f"Jeu de démonstration généré (empreinte `{dataset_hash}`) : 3 produits, 365 jours de ventes, "
           "historique des commandes fournisseur. Les ventes sont censurées par les ruptures.\n",
           _md(estimation) + "\n"]
    if truth:
        tr = pd.DataFrame([{"sku": t["sku"], "vraie demande moyenne": t["demand_mean"],
                            "vrai k": t["dispersion_k"], "vrai délai moyen": sum(t["lead_times"]) / len(t["lead_times"])}
                           for t in truth["products"]])
        out += ["Paramètres réels ayant servi à générer les données (inconnus du modèle, affichés pour contrôle) :\n",
                _md(tr) + "\n"]
    out += ["## 2. Politiques comparées (paramètres calculés à partir des hypothèses)\n",
            _md(policy_tab[policy_tab["sku"] == policy_tab["sku"].iloc[0]].drop(columns="sku")) +
            f"\n\n(paramètres affichés pour `{policy_tab['sku'].iloc[0]}` ; voir l'interface pour les autres produits)\n",
            "## 3. Comparaison — scénario de référence\n",
            f"Expérience n°{main.experiment_id} : graine `{cfg.seed}`, {cfg.n_scenarios} mondes simulés par "
            f"hypothèse de demande × {len(cfg.scenarios)} hypothèses × {len(cfg.policies)} politiques = "
            f"{len(main.df)} simulations de {cfg.horizon_days} jours ({main.duration_s:.0f} s). "
            f"Empreinte de configuration `{cfg.hash()}`.\n"]
    t = s[s["scenario"] == ref].merge(p[p["scenario"] == ref], on=["scenario", "policy"])
    t = t.sort_values("profit_moyen", ascending=False)
    tab = pd.DataFrame({
        "politique": t["policy"],
        "profit moyen (€)": t["profit_moyen"].map(_fmt),
        "IC95 moyenne": [f"[{_fmt(a)} ; {_fmt(b)}]" for a, b in zip(t["ic95_bas"], t["ic95_haut"])],
        "P5 / P95 (€)": [f"{_fmt(a)} / {_fmt(b)}" for a, b in zip(t["profit_p5"], t["profit_p95"])],
        "CVaR 5 % (€)": t["cvar5"].map(_fmt),
        "taux de service": t["taux_service_moyen"].map(lambda x: f"{x:.2%}"),
        "écart vs actuelle (€) [IC95]": [f"{_fmt(d)} [{_fmt(a)} ; {_fmt(b)}]" for d, a, b in
                                         zip(t["delta_profit_moyen"], t["delta_ic95_bas"], t["delta_ic95_haut"])],
        "P(meilleure que actuelle)": t["proba_meilleur"].map(lambda x: f"{x:.0%}"),
    })
    out += [_md(tab) + "\n",
            "Lecture : l'IC95 porte sur la *moyenne simulée* (erreur Monte-Carlo) ; P5/P95 décrivent la "
            "dispersion des résultats d'un monde à l'autre ; l'écart vs actuelle est apparié (mêmes mondes).\n",
            "### Décision recommandée par la règle\n",
            f"- Politique retenue : **{rec['policy']}** ({rec['reason']}, cible de service {cfg.fill_rate_target:.0%}).\n"
            f"- Profit simulé moyen : {_fmt(rec['profit_moyen'])} € sur {cfg.horizon_days} jours, "
            f"taux de service moyen {rec['taux_service_moyen']:.2%}.\n"]
    if rec["delta_vs_baseline"] is not None:
        a, b = rec["delta_ic95"]
        out.append(f"- Écart apparié avec la politique actuelle : {_fmt(rec['delta_vs_baseline'])} € "
                   f"(IC95 [{_fmt(a)} ; {_fmt(b)}]), meilleure dans {rec['proba_meilleur']:.0%} des mondes ; "
                   f"amélioration {'statistiquement nette dans le modèle' if rec['significatif'] else 'NON établie'}.\n")
    out.append("\nCet écart est une propriété du modèle sous ses hypothèses, pas un gain réel attendu.\n")

    out += ["### Selon l'hypothèse de demande\n"]
    hyp = s[s["policy"].isin([rec["policy"], cfg.baseline_policy])]
    hyp = hyp.pivot(index="scenario", columns="policy", values="profit_moyen").reindex([x.name for x in cfg.scenarios])
    hyp = hyp.map(_fmt).reset_index().rename(columns={"scenario": "hypothèse"})
    out += [_md(hyp) + "\n",
            "## 4. Stress tests (scénarios défavorables)\n",
            f"Expérience n°{stress_ids} : la recommandation, la politique actuelle et les meilleures "
            "alternatives sont rejouées dans des mondes défavorables (politiques non recalculées : "
            "elles ignorent le choc).\n"]
    st = stress_summary.copy()
    st_tab = pd.DataFrame({"scénario": st["scenario"], "politique": st["policy"],
                           "profit moyen (€)": st["profit_moyen"].map(_fmt),
                           "CVaR 5 % (€)": st["cvar5"].map(_fmt),
                           "service": st["taux_service_moyen"].map(lambda x: f"{x:.1%}"),
                           "regret (€)": st["regret"].map(_fmt)})
    out += [_md(st_tab) + "\n"]
    worst = st[st["policy"] == rec["policy"]].sort_values("regret", ascending=False).iloc[0]
    out += [f"Regret maximal de **{rec['policy']}** : {_fmt(worst['regret'])} € (scénario « {worst['scenario']} »).\n",
            "## 5. Analyse de sensibilité (un facteur à la fois)\n",
            f"Expérience n°{sens_id}. Chaque paramètre *réel* est déplacé alors que les politiques restent "
            "calculées sur les estimations : on mesure l'effet d'une erreur d'hypothèse.\n"]
    sn = sens_table.copy()
    sens_tab = pd.DataFrame({
        "paramètre": sn["paramètre"], "multiplicateur": sn["multiplicateur"],
        "profit recommandée (€)": sn["profit recommandée"].map(_fmt),
        "variation vs nominal (€)": sn["variation vs nominal (recommandée)"].map(_fmt),
        "écart vs actuelle (€) [IC95]": [f"{_fmt(d)} [{_fmt(a)} ; {_fmt(b)}]" for d, a, b in
                                         zip(sn["écart recommandée - référence"], sn["IC95 écart bas"], sn["IC95 écart haut"])],
        "P(meilleure)": sn["proba recommandée meilleure"].map(lambda x: f"{x:.0%}"),
    })
    out += [_md(sens_tab) + "\n", "## 6. Validation du modèle\n"]
    vt = pd.DataFrame([{"contrôle": c["contrôle"], "attendu": c["attendu"], "obtenu": c["obtenu"],
                        "tolérance": c["tolérance"], "résultat": "OK" if c["réussi"] else "ÉCHEC"} for c in validation])
    out += [_md(vt) + "\n", f"{sum(c['réussi'] for c in validation)}/{len(validation)} contrôles réussis.\n"]
    if repro:
        out += ["## 7. Reproduction\n",
                f"L'expérience n°{repro['experiment_id']} a été rejouée à partir de sa seule configuration "
                f"enregistrée : empreinte stockée `{repro['stored_hash']}`, empreinte recalculée "
                f"`{repro['new_hash']}` → {'identique' if repro['identical'] else 'DIFFÉRENTE'}.\n"]
    out += ["## Limites\n",
            "- Données fictives ; modèle simplifié (ventes perdues, pas de commandes en attente, pas de promotions, "
            "pas de contraintes de trésorerie ni de capacité, produits indépendants).\n"
            "- L'incertitude affichée est celle du modèle (aléa + incertitude d'estimation de la demande moyenne) ; "
            "l'erreur de spécification du modèle n'est pas quantifiée.\n"
            "- Le stock restant en fin d'horizon est valorisé au coût d'achat (pas de dépréciation).\n"]
    return "\n".join(out)
