"""Tests des données, de l'estimation, de l'analyse et de la reproductibilité de bout en bout."""

import numpy as np
import pandas as pd
import pytest

from mirror import analysis, data, pipeline
from mirror.experiment import results_hash, run_experiment
from mirror.storage import Store


@pytest.fixture(scope="module")
def demo():
    return data.generate_demo_dataset(2025)


@pytest.fixture(scope="module")
def small_cfg(demo):
    ds, _ = demo
    products, _ = data.estimate_assumptions(ds)
    cfg = pipeline.default_config(products, start_weekday=3, seed=5, n_scenarios=60, horizon_days=60)
    return cfg


def test_demo_dataset_is_valid_and_deterministic(demo):
    ds, _ = demo
    assert data.validate_dataset(ds) == []
    ds2, _ = data.generate_demo_dataset(2025)
    assert data.dataset_hash(ds) == data.dataset_hash(ds2)
    assert data.dataset_hash(data.generate_demo_dataset(2026)[0]) != data.dataset_hash(ds)


def test_validation_rejects_bad_data(demo):
    ds, _ = demo
    bad = {k: v.copy() for k, v in ds.items()}
    bad["sales"].loc[0, "units_sold"] = -1
    bad["products"].loc[0, "price"] = 1.0
    bad["sales"] = bad["sales"].drop(columns="stock_end")
    errs = data.validate_dataset(bad)
    assert any("stock_end" in e for e in errs)
    bad["sales"]["stock_end"] = 1
    errs = data.validate_dataset(bad)
    assert any("négatifs" in e for e in errs) and any("prix <= coût" in e for e in errs)


def test_estimation_recovers_true_parameters(demo):
    ds, truth = demo
    products, rep = data.estimate_assumptions(ds)
    for p, t in zip(products, truth["products"]):
        assert p.demand_mean == pytest.approx(t["demand_mean"], rel=0.10), p.sku
        assert p.lead_time_mean == pytest.approx(np.mean(t["lead_times"]), abs=1.0), p.sku
        assert abs(np.mean(p.weekday_factors) - 1) < 1e-3
    # Les jours de rupture censurent la demande : l'estimation naïve est plus basse.
    r = rep.set_index("sku")
    assert (r["demande moyenne estimée (jours sans rupture)"] >= r["demande moyenne naïve (tous jours)"]).all()


def test_csv_roundtrip(demo, tmp_path):
    ds, _ = demo
    data.save_dataset_csv(ds, tmp_path)
    again = data.load_dataset_csv(tmp_path)
    assert data.validate_dataset(again) == []
    assert data.dataset_hash(again) == data.dataset_hash(ds)


def test_experiment_shape_and_crn(small_cfg):
    df = run_experiment(small_cfg)
    assert len(df) == small_cfg.n_scenarios * len(small_cfg.scenarios) * len(small_cfg.policies)
    assert df["fill_rate"].between(0, 1).all()
    # Nombres aléatoires communs : la demande d'un monde ne dépend pas de la politique.
    g = df[df["scenario"] == "référence"].groupby("world")["demand_units"].nunique()
    assert (g == 1).all()


def test_analysis_outputs(small_cfg):
    df = run_experiment(small_cfg)
    summary, paired, rec = pipeline.analyze(small_cfg, df)
    assert set(summary["policy"]) == {p.name for p in small_cfg.policies}
    assert (summary["ic95_bas"] <= summary["profit_moyen"]).all()
    assert (summary["cvar5"] <= summary["profit_p5"] + 1e-9).all()
    base = paired[paired["policy"] == "actuelle"]
    assert np.allclose(base["delta_profit_moyen"], 0)
    assert rec["policy"] in set(summary["policy"])
    eligible = summary[(summary["scenario"] == "référence") & (summary["taux_service_moyen"] >= small_cfg.fill_rate_target)]
    if len(eligible):
        assert rec["profit_moyen"] == pytest.approx(eligible["profit_moyen"].max())


def test_cvar():
    x = np.arange(100.0)
    assert analysis.cvar(x, 0.05) == pytest.approx(2.0)


def test_sensitivity_directions(small_cfg):
    _, _, tab = analysis.run_sensitivity(small_cfg, "actuelle", "sQ z=1.5", n_scenarios=60)
    t = tab.set_index(["paramètre", "multiplicateur"])["variation vs nominal (recommandée)"]
    # Signes attendus par construction du modèle
    assert t[("prix de vente", 1.1)] > 0 > t[("prix de vente", 0.9)]
    assert t[("coût d'achat", 1.2)] < 0 < t[("coût d'achat", 0.9)]
    assert t[("demande moyenne", 1.2)] > 0 > t[("demande moyenne", 0.8)]
    assert t[("coût de possession", 2.0)] < 0


def test_store_and_reproduce(small_cfg, tmp_path):
    store = Store(tmp_path / "t.db")
    res = pipeline.run_and_store(small_cfg, "comparaison", store, "abc")
    cfg2, df2, meta = store.load_experiment(res.experiment_id)
    assert cfg2 == small_cfg
    assert results_hash(df2) == results_hash(res.df) == meta["results_hash"]
    r = pipeline.reproduce(store, res.experiment_id)
    assert r["identical"]
    assert len(store.list_experiments()) == 1


def test_stress_scenarios_hurt_or_do_not_help(small_cfg):
    scfg = pipeline.stress_config(small_cfg, ["actuelle", "sQ z=1.5"], n_scenarios=60)
    s = analysis.summarize(run_experiment(scfg), scfg.fill_rate_target).set_index(["scenario", "policy"])
    for pol in ["actuelle", "sQ z=1.5"]:
        ref = s.loc[("référence (rappel)", pol), "profit_moyen"]
        for scen in ["stress: effondrement demande", "stress: délais fournisseur x2",
                     "stress: rupture fournisseur", "stress: coûts d'achat +25 %"]:
            assert s.loc[(scen, pol), "profit_moyen"] < ref, (scen, pol)
