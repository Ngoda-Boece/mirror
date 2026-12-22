"""Orchestration partagée par la CLI et l'interface : configuration, analyses, reproduction."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from . import analysis
from .config import ExperimentConfig, ProductAssumptions
from .experiment import results_hash, timed_run
from .scenarios import candidate_policies, demand_hypotheses, stress_scenarios
from .storage import Store, versions


def default_config(products: list[ProductAssumptions], start_weekday: int, *, seed: int = 42,
                   n_scenarios: int = 1000, horizon_days: int = 90, fill_rate_target: float = 0.95,
                   name: str = "comparaison des politiques") -> ExperimentConfig:
    return ExperimentConfig(name=name, seed=seed, n_scenarios=n_scenarios, horizon_days=horizon_days,
                            start_weekday=start_weekday, products=products,
                            policies=candidate_policies(), scenarios=demand_hypotheses(),
                            fill_rate_target=fill_rate_target, baseline_policy="actuelle")


@dataclass
class Analysis:
    cfg: ExperimentConfig
    df: pd.DataFrame
    summary: pd.DataFrame
    paired: pd.DataFrame
    recommendation: dict
    experiment_id: int | None
    duration_s: float


def analyze(cfg: ExperimentConfig, df: pd.DataFrame, reference_scenario: str | None = None) -> tuple:
    summary = analysis.summarize(df, cfg.fill_rate_target)
    paired = analysis.paired_vs_baseline(df, cfg.baseline_policy)
    scen = reference_scenario or cfg.scenarios[0].name
    rec = analysis.recommend(summary, paired, scen, cfg.fill_rate_target, cfg.baseline_policy)
    return summary, paired, rec


def run_and_store(cfg: ExperimentConfig, kind: str, store: Store | None, dataset_hash: str | None,
                  progress=None, notes: str = "") -> Analysis:
    df, dt = timed_run(cfg, progress)
    summary, paired, rec = analyze(cfg, df)
    exp_id = None
    if store is not None:
        exp_id = store.save_experiment(cfg, kind, df, results_hash(df), dataset_hash, dt, notes)
    return Analysis(cfg, df, summary, paired, rec, exp_id, dt)


def stress_config(cfg: ExperimentConfig, policies: list[str], n_scenarios: int | None = None) -> ExperimentConfig:
    scens = [replace(cfg.scenarios[0], name="référence (rappel)")] + stress_scenarios(cfg.horizon_days)
    return replace(cfg, name=f"{cfg.name} — stress tests", scenarios=scens,
                   policies=[cfg.policy(p) for p in dict.fromkeys(policies)],
                   n_scenarios=n_scenarios or cfg.n_scenarios)


def top_policies(summary: pd.DataFrame, scenario: str, fill_target: float, k: int = 3) -> list[str]:
    s = summary[(summary["scenario"] == scenario) & (summary["taux_service_moyen"] >= fill_target)]
    return s.sort_values("profit_moyen", ascending=False)["policy"].head(k).tolist()


def reproduce(store: Store, exp_id: int) -> dict:
    """Rejoue une expérience enregistrée à partir de sa seule configuration JSON."""
    cfg, stored_df, meta = store.load_experiment(exp_id)
    df, dt = timed_run(cfg)
    new_hash = results_hash(df)
    return {"experiment_id": exp_id, "stored_hash": meta["results_hash"], "new_hash": new_hash,
            "identical": new_hash == meta["results_hash"] and results_hash(stored_df) == new_hash,
            "duration_s": dt, "versions_at_save": meta["versions"],
            "versions_now": versions()}
