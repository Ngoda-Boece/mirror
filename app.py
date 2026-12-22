"""Interface locale MIRROR — lancer avec :  streamlit run app.py"""

from __future__ import annotations

import os
from dataclasses import asdict, replace
from io import StringIO
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from mirror import DISCLAIMER, analysis, data, pipeline, validation
from mirror.config import ProductAssumptions
from mirror.experiment import policy_table, results_hash
from mirror.model import simulate
from mirror.scenarios import demand_hypotheses, sample_world
from mirror.config import resolve_policy
from mirror.storage import Store

ROOT = Path(__file__).resolve().parent
BLUE, ORANGE, GRAY = "#2a78d6", "#eb6834", "#9a9a94"
CATEGORICAL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]

st.set_page_config(page_title="MIRROR — laboratoire de simulation", layout="wide")
store = Store(os.environ.get("MIRROR_DB", ROOT / "mirror.db"))


def badge(kind: str) -> None:
    text = {"obs": "DONNÉES OBSERVÉES (fictives)", "hyp": "HYPOTHÈSES",
            "sim": "VALEURS SIMULÉES — pas des résultats réels"}[kind]
    st.caption(f"**{text}**")


@st.cache_data(show_spinner=False)
def demo_dataset(seed: int):
    return data.generate_demo_dataset(seed)


# ------------------------------------------------------------------ barre latérale : données
st.sidebar.title("MIRROR")
st.sidebar.warning(DISCLAIMER)
source = st.sidebar.radio("Source des données", ["Démo fictive", "Importer des CSV"])
ds, truth = None, None
if source == "Démo fictive":
    demo_seed = st.sidebar.number_input("Graine du jeu de démonstration", value=2025, step=1)
    ds, truth = demo_dataset(int(demo_seed))
else:
    files = {k: st.sidebar.file_uploader(f, type="csv") for k, f in data.FILES.items()}
    if all(files.values()):
        try:
            ds = {k: pd.read_csv(StringIO(f.getvalue().decode("utf-8-sig")),
                                 keep_default_na=(k != "purchase_orders")) for k, f in files.items()}
        except ValueError as exc:  # encodage, fichier vide ou mal formé
            st.error(f"Fichier CSV illisible (UTF-8 et virgules attendus) : {exc}")
            st.stop()
    st.sidebar.caption("Format : voir README (products.csv, sales.csv, purchase_orders.csv).")

st.title("MIRROR — double numérique simplifié d'une boutique en ligne")
st.info(DISCLAIMER, icon="⚠️")
if ds is None:
    st.write("Chargez les trois fichiers CSV ou choisissez le jeu de démonstration.")
    st.stop()

errors = data.validate_dataset(ds)
if errors:
    st.error("Données refusées :\n\n- " + "\n- ".join(errors))
    st.stop()
for w in data.dataset_warnings(ds):
    st.warning(w)
ds_hash = data.dataset_hash(ds)
store.save_dataset(ds, ds_hash, "démo fictive" if source == "Démo fictive" else "import CSV")
start_weekday = (pd.to_datetime(ds["sales"]["date"]).max() + pd.Timedelta(days=1)).weekday()
estimated, est_report = data.estimate_assumptions(ds)

tabs = st.tabs(["1. Données", "2. Modèle & hypothèses", "3. Comparaison", "4. Stress tests",
                "5. Sensibilité", "6. Validation", "7. Historique"])

# ------------------------------------------------------------------ 1. données observées
with tabs[0]:
    badge("obs")
    st.write(f"Empreinte du jeu de données : `{ds_hash}`")
    c1, c2 = st.columns([1, 2])
    c1.subheader("Produits")
    c1.dataframe(ds["products"], hide_index=True)
    c1.subheader("Commandes fournisseur")
    c1.dataframe(ds["purchase_orders"], hide_index=True, height=250)
    sales = ds["sales"].copy()
    sales["date"] = pd.to_datetime(sales["date"])
    sales["rupture"] = sales["stock_end"] == 0
    c2.subheader("Ventes journalières observées")
    base = alt.Chart(sales).encode(x=alt.X("date:T", title=None))
    line = base.mark_line(strokeWidth=1.5, color=BLUE).encode(
        y=alt.Y("units_sold:Q", title="unités vendues"),
        tooltip=["date:T", "sku", "units_sold", "stock_end"])
    pts = base.transform_filter("datum.rupture").mark_point(
        shape="triangle-down", size=60, filled=True, color=ORANGE).encode(
        y="units_sold:Q", tooltip=["date:T", "sku", "units_sold", "stock_end"])
    c2.altair_chart((line + pts).properties(height=150, width=700).facet(row=alt.Row("sku:N", title=None))
                    .resolve_scale(y="independent"))
    c2.caption("▼ orange : jour terminé en rupture (stock nul) — la demande réelle est inconnue (censurée).")
    if truth:
        with st.expander("Vérité cachée du jeu de démonstration (uniquement pour contrôler l'estimation)"):
            st.dataframe(pd.DataFrame(truth["products"])[["sku", "demand_mean", "dispersion_k", "lead_times"]],
                         hide_index=True)
            st.write("Ventes réellement perdues pendant l'historique (non observables) :", truth["true_lost_units"])

# ------------------------------------------------------------------ 2. hypothèses
with tabs[1]:
    badge("hyp")
    st.subheader("Estimation à partir des données observées")
    st.dataframe(est_report, hide_index=True)
    st.subheader("Hypothèses de planification (modifiables)")
    st.caption("Les politiques sont calculées à partir de ces valeurs. Toute modification est enregistrée "
               "dans la configuration de l'expérience.")
    editable = pd.DataFrame([{k: v for k, v in asdict(p).items() if k not in ("weekday_factors", "lead_times", "source")}
                             for p in estimated])
    edited = st.data_editor(editable, hide_index=True, disabled=["sku", "name"], key="assumptions_editor")
    products: list[ProductAssumptions] = []
    for p, (_, row) in zip(estimated, edited.iterrows()):
        changes = {k: (None if pd.isna(row[k]) else float(row[k])) for k in editable.columns if k not in ("sku", "name")}
        changes["initial_stock"] = int(changes["initial_stock"])
        q = replace(p, **changes)
        if q != p:
            q = replace(q, source="modifié par l'utilisateur")
        products.append(q)
    c1, c2 = st.columns(2)
    c1.write("**Saisonnalité hebdomadaire estimée** (lundi → dimanche)")
    c1.dataframe(pd.DataFrame({p.sku: p.weekday_factors for p in products},
                              index=["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]))
    c2.write("**Délais fournisseur observés** (échantillon ré-échantillonné par le modèle)")
    c2.dataframe(pd.DataFrame({"sku": [p.sku for p in products],
                               "délais (j)": [", ".join(map(str, p.lead_times)) for p in products]}), hide_index=True)
    with st.expander("Équations et règles du modèle (MODEL.md)", expanded=False):
        st.markdown((ROOT / "MODEL.md").read_text(encoding="utf-8"))

# ------------------------------------------------------------------ 3. comparaison
with tabs[2]:
    st.subheader("Comparer des politiques de réapprovisionnement")
    c1, c2, c3, c4 = st.columns(4)
    n = c1.number_input("Mondes simulés par hypothèse", 100, 10000, 1000, step=100)
    seed = c2.number_input("Graine aléatoire", value=42, step=1)
    horizon = c3.number_input("Horizon (jours)", 30, 365, 90, step=10)
    target = c4.slider("Cible de taux de service", 0.80, 0.999, 0.95, 0.005)
    cfg = pipeline.default_config(products, start_weekday, seed=int(seed), n_scenarios=int(n),
                                  horizon_days=int(horizon), fill_rate_target=float(target))
    hyp_names = st.multiselect("Hypothèses de demande", [s.name for s in cfg.scenarios],
                               default=[s.name for s in cfg.scenarios])
    pol_names = st.multiselect("Politiques", [p.name for p in cfg.policies], default=[p.name for p in cfg.policies])
    if "actuelle" not in pol_names:
        pol_names = ["actuelle"] + pol_names
    if "référence" not in hyp_names:
        hyp_names = ["référence"] + hyp_names
    cfg = replace(cfg, scenarios=[cfg.scenario(h) for h in hyp_names], policies=[cfg.policy(p) for p in pol_names])
    with st.expander("Paramètres effectifs des politiques (s, Q, S, R) par produit"):
        st.dataframe(policy_table(cfg), hide_index=True)
    n_sims = cfg.n_scenarios * len(cfg.scenarios) * len(cfg.policies)
    if st.button(f"Lancer ({n_sims:,} simulations, ≈ {n_sims * 0.002:.0f} s)".replace(",", " "), type="primary"):
        bar = st.progress(0.0)
        res = pipeline.run_and_store(cfg, "comparaison", store, ds_hash, progress=bar.progress)
        st.session_state["main"] = res
        st.session_state.pop("stress", None)
        st.session_state.pop("sens", None)

    res = st.session_state.get("main")
    if res:
        badge("sim")
        rec, rcfg = res.recommendation, res.cfg
        st.write(f"Expérience n°{res.experiment_id} — graine `{rcfg.seed}`, empreinte `{rcfg.hash()}`, "
                 f"{len(res.df):,} simulations en {res.duration_s:.0f} s.".replace(",", " "))
        delta = ""
        if rec["delta_vs_baseline"] is not None and rec["policy"] != rcfg.baseline_policy:
            a, b = rec["delta_ic95"]
            delta = (f" Écart apparié avec la politique actuelle : **{rec['delta_vs_baseline']:+,.0f} €** "
                     f"(IC95 [{a:+,.0f} ; {b:+,.0f}]), meilleure dans {rec['proba_meilleur']:.0%} des mondes simulés"
                     f" — {'amélioration nette dans le modèle' if rec['significatif'] else 'amélioration NON établie'}.")
        st.success(f"Règle de décision → **{rec['policy']}** ({rec['reason']}). Profit simulé moyen "
                   f"{rec['profit_moyen']:,.0f} € sur {rcfg.horizon_days} j, service {rec['taux_service_moyen']:.2%}."
                   + delta + "\n\nIl s'agit d'un résultat du modèle sous ses hypothèses, pas d'un gain garanti.")
        scen = st.selectbox("Hypothèse affichée", [s.name for s in rcfg.scenarios])
        s = res.summary[res.summary["scenario"] == scen].merge(
            res.paired[res.paired["scenario"] == scen], on=["scenario", "policy"])
        s["rôle"] = s["policy"].map(lambda p: "recommandée" if p == rec["policy"] else
                                    ("actuelle" if p == rcfg.baseline_policy else "autre"))
        color = alt.Color("rôle:N", scale=alt.Scale(domain=["recommandée", "actuelle", "autre"],
                                                    range=[BLUE, ORANGE, GRAY]), legend=alt.Legend(title=None))
        order = s.sort_values("profit_moyen", ascending=False)["policy"].tolist()
        y = alt.Y("policy:N", sort=order, title=None)
        tip = [alt.Tooltip("policy", title="politique"), alt.Tooltip("profit_moyen", format=",.0f", title="moyenne"),
               alt.Tooltip("ic95_bas", format=",.0f"), alt.Tooltip("ic95_haut", format=",.0f"),
               alt.Tooltip("profit_p5", format=",.0f", title="P5"), alt.Tooltip("profit_p95", format=",.0f", title="P95"),
               alt.Tooltip("taux_service_moyen", format=".2%", title="service")]
        rng = alt.Chart(s).mark_rule(strokeWidth=2, opacity=0.5).encode(
            y=y, x=alt.X("profit_p5:Q", title="profit simulé sur l'horizon (€) — P5 à P95, point = moyenne",
                         scale=alt.Scale(zero=False)), x2="profit_p95:Q", color=color, tooltip=tip)
        dot = alt.Chart(s).mark_circle(size=90, opacity=1).encode(y=y, x="profit_moyen:Q", color=color, tooltip=tip)
        c1, c2 = st.columns(2)
        c1.altair_chart((rng + dot).properties(height=30 * len(s) + 40), use_container_width=True)
        sc = alt.Chart(s).mark_circle(size=90).encode(
            x=alt.X("taux_service_moyen:Q", title="taux de service moyen", axis=alt.Axis(format="%"),
                    scale=alt.Scale(zero=False)),
            y=alt.Y("profit_moyen:Q", title="profit moyen (€)", scale=alt.Scale(zero=False)), color=color, tooltip=tip)
        rule = alt.Chart(pd.DataFrame({"x": [rcfg.fill_rate_target]})).mark_rule(strokeDash=[4, 4], color=GRAY).encode(x="x:Q")
        c2.altair_chart((sc + rule).properties(height=30 * len(s) + 40), use_container_width=True)
        c2.caption("Ligne pointillée : cible de taux de service.")
        cols = ["policy", "profit_moyen", "ic95_bas", "ic95_haut", "profit_p5", "profit_p95", "cvar5",
                "taux_service_moyen", "proba_service_sous_cible", "delta_profit_moyen", "delta_ic95_bas",
                "delta_ic95_haut", "proba_meilleur", "stock_moyen_valeur", "commandes_moy"]
        st.dataframe(s[cols].sort_values("profit_moyen", ascending=False).round(3), hide_index=True)
        st.caption("IC95 = incertitude Monte-Carlo sur la moyenne. P5/P95 et CVaR 5 % = dispersion entre mondes. "
                   "delta_* = différence appariée avec la politique actuelle (mêmes mondes simulés).")
        with st.expander("Trajectoire d'un monde simulé (exemple)"):
            w_idx = st.number_input("Monde n°", 0, rcfg.n_scenarios - 1, 0)
            pol = st.selectbox("Politique", [rec["policy"], rcfg.baseline_policy])
            world = sample_world(rcfg, rcfg.scenario(scen), int(w_idx))
            _, tr, _ = simulate(world, {p.sku: resolve_policy(rcfg.policy(pol), p) for p in rcfg.products}, trace=True)
            ch = alt.Chart(tr).mark_line(strokeWidth=1.5, color=BLUE).encode(
                x=alt.X("day:Q", title="jour simulé"), y=alt.Y("stock_end:Q", title="stock fin de journée"),
                tooltip=["day", "sku", "demand", "sales", "lost", "stock_end", "on_order", "order_qty"])
            st.altair_chart(ch.properties(height=140, width=900).facet(row=alt.Row("sku:N", title=None))
                            .resolve_scale(y="independent"))

# ------------------------------------------------------------------ 4. stress tests
with tabs[3]:
    res = st.session_state.get("main")
    if not res:
        st.write("Lancez d'abord une comparaison (onglet 3).")
    else:
        rcfg, rec = res.cfg, res.recommendation
        top = pipeline.top_policies(res.summary, rcfg.scenarios[0].name, rcfg.fill_rate_target)
        default = list(dict.fromkeys([rcfg.baseline_policy, rec["policy"]] + top))
        pols = st.multiselect("Politiques à tester", [p.name for p in rcfg.policies], default=default[:5],
                              max_selections=6)
        n_st = st.number_input("Mondes par scénario de stress", 100, 5000, min(rcfg.n_scenarios, 1000), step=100)
        scfg = pipeline.stress_config(rcfg, pols, int(n_st))
        st.dataframe(pd.DataFrame([{"scénario": s.name, "description": s.description} for s in scfg.scenarios]),
                     hide_index=True)
        if st.button("Lancer les stress tests", type="primary"):
            bar = st.progress(0.0)
            st.session_state["stress"] = pipeline.run_and_store(scfg, "stress", store, ds_hash, progress=bar.progress)
        sres = st.session_state.get("stress")
        if sres:
            badge("sim")
            rob = analysis.robustness(sres.summary, [p.name for p in sres.cfg.policies])
            names = [p.name for p in sres.cfg.policies]
            color = alt.Color("policy:N", scale=alt.Scale(domain=names, range=CATEGORICAL[:len(names)]),
                              legend=alt.Legend(title="politique", orient="top"))
            ch = alt.Chart(rob).mark_circle(size=90).encode(
                y=alt.Y("scenario:N", title=None, sort=[s.name for s in sres.cfg.scenarios]),
                x=alt.X("profit_moyen:Q", title="profit moyen simulé (€)", scale=alt.Scale(zero=False)),
                color=color, tooltip=["scenario", "policy", alt.Tooltip("profit_moyen", format=",.0f"),
                                      alt.Tooltip("cvar5", format=",.0f"), alt.Tooltip("taux_service_moyen", format=".1%"),
                                      alt.Tooltip("regret", format=",.0f")])
            st.altair_chart(ch.properties(height=40 * len(sres.cfg.scenarios)), use_container_width=True)
            st.dataframe(rob[["scenario", "policy", "profit_moyen", "ic95_bas", "ic95_haut", "cvar5",
                              "taux_service_moyen", "proba_service_sous_cible", "regret"]].round(3), hide_index=True)
            worst = rob.groupby("policy")["regret"].max().sort_values()
            st.write("**Regret maximal par politique** (écart au meilleur profit moyen du scénario, pire cas) :")
            st.dataframe(worst.rename("regret max (€)").round(0))

# ------------------------------------------------------------------ 5. sensibilité
with tabs[4]:
    res = st.session_state.get("main")
    if not res:
        st.write("Lancez d'abord une comparaison (onglet 3).")
    else:
        rcfg, rec = res.cfg, res.recommendation
        st.write(f"Paramètres réels déplacés un par un ; politiques **{rec['policy']}** et "
                 f"**{rcfg.baseline_policy}** calculées sur les hypothèses nominales.")
        n_se = st.number_input("Mondes par niveau", 50, 3000, 300, step=50)
        if st.button("Lancer l'analyse de sensibilité", type="primary"):
            with st.spinner("Simulation…"):
                scfg, sdf, tab = analysis.run_sensitivity(rcfg, rcfg.baseline_policy, rec["policy"], int(n_se))
                sid = store.save_experiment(scfg, "sensibilité", sdf, results_hash(sdf), ds_hash)
            st.session_state["sens"] = (sid, tab)
        sens = st.session_state.get("sens")
        if sens:
            badge("sim")
            sid, tab = sens
            st.write(f"Expérience n°{sid}")
            t = tab.copy()
            t["niveau"] = t.groupby("paramètre").cumcount().map({0: "bas", 1: "haut"})
            t["libellé"] = t["paramètre"] + " ×" + t["multiplicateur"].astype(str)
            order = (t.groupby("paramètre")["variation vs nominal (recommandée)"].apply(lambda x: x.abs().max())
                     .sort_values(ascending=False).index.tolist())
            ch = alt.Chart(t).mark_bar(height=14, cornerRadius=3).encode(
                y=alt.Y("paramètre:N", sort=order, title=None),
                x=alt.X("variation vs nominal (recommandée):Q", title=f"variation du profit moyen de « {rec['policy']} » (€)"),
                color=alt.Color("niveau:N", scale=alt.Scale(domain=["bas", "haut"], range=[BLUE, ORANGE]),
                                legend=alt.Legend(title="niveau du paramètre", orient="top")),
                tooltip=["libellé", alt.Tooltip("variation vs nominal (recommandée):Q", format=",.0f"),
                         alt.Tooltip("écart recommandée - référence:Q", format=",.0f"),
                         alt.Tooltip("proba recommandée meilleure:Q", format=".0%")])
            st.altair_chart(ch.properties(height=40 * len(order)), use_container_width=True)
            st.dataframe(tab.round(3), hide_index=True)
            st.caption("« écart recommandée - référence » : la recommandation reste-t-elle meilleure que la politique "
                       "actuelle si l'hypothèse est fausse ? (IC95 apparié)")

# ------------------------------------------------------------------ 6. validation
with tabs[5]:
    st.write("Contrôles du modèle sur des cas dont le résultat est connu analytiquement ou par construction.")
    fast = st.checkbox("Version rapide (moins de mondes)", value=True)
    if st.button("Exécuter les contrôles", type="primary"):
        with st.spinner("Contrôles en cours…"):
            st.session_state["checks"] = validation.run_all(fast=fast)
    checks = st.session_state.get("checks")
    if checks:
        ok = sum(c["réussi"] for c in checks)
        (st.success if ok == len(checks) else st.error)(f"{ok}/{len(checks)} contrôles réussis")
        st.dataframe(pd.DataFrame(checks).astype({"attendu": str, "obtenu": str, "tolérance": str}), hide_index=True)

# ------------------------------------------------------------------ 7. historique
with tabs[6]:
    exps = store.list_experiments()
    st.dataframe(exps, hide_index=True)
    if len(exps):
        eid = st.selectbox("Expérience", exps["id"].tolist())
        cfg_e, _, meta = store.load_experiment(int(eid))
        c1, c2 = st.columns(2)
        c1.write(f"Empreinte des résultats enregistrés : `{meta['results_hash']}` — versions : {meta['versions']}")
        if c2.button("Rejouer et vérifier la reproductibilité"):
            with st.spinner("Ré-exécution à partir de la configuration enregistrée…"):
                r = pipeline.reproduce(store, int(eid))
            (st.success if r["identical"] else st.error)(
                f"Empreinte recalculée `{r['new_hash']}` — {'identique' if r['identical'] else 'DIFFÉRENTE'}")
        st.download_button("Télécharger la configuration (JSON)", cfg_e.to_json(), f"experience_{eid}.json")
        with st.expander("Configuration complète"):
            st.json(cfg_e.to_dict())
