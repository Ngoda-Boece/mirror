"""Exécution d'expériences : politiques x scénarios x mondes simulés."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace

import pandas as pd

from .config import ExperimentConfig, ScenarioSpec, resolve_policy
from .model import METRICS, simulate
from .scenarios import sample_world


def resolved_policies(cfg: ExperimentConfig) -> dict[str, dict]:
    return {pol.name: {p.sku: resolve_policy(pol, p) for p in cfg.products} for pol in cfg.policies}


def policy_table(cfg: ExperimentConfig) -> pd.DataFrame:
    rows = []
    for pol_name, by_sku in resolved_policies(cfg).items():
        for sku, r in by_sku.items():
            rows.append({"politique": pol_name, "sku": sku, "type": r.kind, "s": r.s,
                         "Q": r.Q if r.kind == "sQ" else None,
                         "S": r.S if r.kind in ("sS", "RS") else None,
                         "R": r.R, "stock de sécurité": round(r.notes["safety_stock"], 1),
                         "période de protection P (j)": round(r.notes["P"], 2)})
    return pd.DataFrame(rows)


def run_experiment(cfg: ExperimentConfig, progress=None) -> pd.DataFrame:
    """Simule chaque politique sur `n_scenarios` mondes pour chaque scénario.

    Une ligne par (scénario, politique, monde n). Le monde n est identique pour
    toutes les politiques (nombres aléatoires communs).
    """
    pols = resolved_policies(cfg)
    rows = []
    total = cfg.n_scenarios * len(cfg.scenarios)
    done = 0
    for scen in cfg.scenarios:
        for n in range(cfg.n_scenarios):
            world = sample_world(cfg, scen, n)
            for name, by_sku in pols.items():
                m = simulate(world, by_sku)
                rows.append({"scenario": scen.name, "policy": name, "world": n,
                             **{k: m[k] for k in METRICS}})
            done += 1
            if progress and (done % 50 == 0 or done == total):
                progress(done / total)
    return pd.DataFrame(rows)


def results_hash(df: pd.DataFrame) -> str:
    """Empreinte des résultats (arrondis à 1e-6) pour vérifier la reproduction."""
    cols = ["scenario", "policy", "world"] + METRICS
    canon = df[cols].sort_values(["scenario", "policy", "world"]).round(6)
    return hashlib.sha256(canon.to_csv(index=False).encode("utf-8")).hexdigest()[:16]


def timed_run(cfg: ExperimentConfig, progress=None) -> tuple[pd.DataFrame, float]:
    t0 = time.perf_counter()
    df = run_experiment(cfg, progress)
    return df, time.perf_counter() - t0


def with_scenarios(cfg: ExperimentConfig, scenarios: list[ScenarioSpec], *,
                   policies: list[str] | None = None, n_scenarios: int | None = None,
                   name: str | None = None) -> ExperimentConfig:
    pol = cfg.policies if policies is None else [cfg.policy(p) for p in policies]
    return replace(cfg, scenarios=scenarios, policies=pol, name=name or cfg.name,
                   n_scenarios=n_scenarios or cfg.n_scenarios)
