"""Journal SQLite des jeux de données et des expériences (reproductibilité).

Tables :
  datasets     : un jeu de données observées (empreinte, source, CSV sérialisés)
  experiments  : configuration complète (JSON), graine, versions, empreinte des résultats
  results      : une ligne par (expérience, scénario, politique, monde) — valeurs SIMULÉES
"""

from __future__ import annotations

import json
import platform
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import simpy

from . import __version__
from .config import ExperimentConfig
from .model import METRICS

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    products_csv TEXT NOT NULL,
    sales_csv TEXT NOT NULL,
    purchase_orders_csv TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    seed INTEGER NOT NULL,
    n_scenarios INTEGER NOT NULL,
    config_hash TEXT NOT NULL,
    config_json TEXT NOT NULL,
    dataset_hash TEXT,
    results_hash TEXT NOT NULL,
    duration_s REAL,
    versions_json TEXT NOT NULL,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS results (
    experiment_id INTEGER NOT NULL REFERENCES experiments(id),
    scenario TEXT NOT NULL,
    policy TEXT NOT NULL,
    world INTEGER NOT NULL,
    {metrics}
);
CREATE INDEX IF NOT EXISTS idx_results_exp ON results(experiment_id);
""".replace("{metrics}", ",\n    ".join(f"{m} REAL NOT NULL" for m in METRICS))


def versions() -> dict:
    return {"mirror": __version__, "python": platform.python_version(), "numpy": np.__version__,
            "pandas": pd.__version__, "simpy": simpy.__version__}


class Store:
    def __init__(self, path: str | Path = "mirror.db"):
        self.path = str(path)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def save_dataset(self, ds: dict[str, pd.DataFrame], ds_hash: str, source: str) -> None:
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO datasets VALUES (?,?,?,?,?,?)", (
                ds_hash, _now(), source, ds["products"].to_csv(index=False),
                ds["sales"].to_csv(index=False), ds["purchase_orders"].to_csv(index=False)))

    def save_experiment(self, cfg: ExperimentConfig, kind: str, df: pd.DataFrame, res_hash: str,
                        dataset_hash: str | None = None, duration_s: float | None = None,
                        notes: str = "") -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO experiments (created_at, kind, name, seed, n_scenarios, config_hash,"
                " config_json, dataset_hash, results_hash, duration_s, versions_json, notes)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (_now(), kind, cfg.name, cfg.seed, cfg.n_scenarios, cfg.hash(), cfg.to_json(),
                 dataset_hash, res_hash, duration_s, json.dumps(versions()), notes))
            exp_id = cur.lastrowid
            out = df[["scenario", "policy", "world"] + METRICS].copy()
            out.insert(0, "experiment_id", exp_id)
            out.to_sql("results", c, if_exists="append", index=False)
        return exp_id

    def list_experiments(self) -> pd.DataFrame:
        with self._conn() as c:
            return pd.read_sql(
                "SELECT id, created_at, kind, name, seed, n_scenarios, config_hash, dataset_hash,"
                " results_hash, round(duration_s, 1) AS duration_s, notes FROM experiments"
                " ORDER BY id DESC", c)

    def load_experiment(self, exp_id: int) -> tuple[ExperimentConfig, pd.DataFrame, dict]:
        with self._conn() as c:
            row = c.execute("SELECT config_json, results_hash, kind, versions_json, dataset_hash"
                            " FROM experiments WHERE id=?", (exp_id,)).fetchone()
            if row is None:
                raise KeyError(f"expérience {exp_id} introuvable")
            df = pd.read_sql("SELECT * FROM results WHERE experiment_id=?", c, params=(exp_id,))
        meta = {"results_hash": row[1], "kind": row[2], "versions": json.loads(row[3]),
                "dataset_hash": row[4]}
        return ExperimentConfig.from_json(row[0]), df.drop(columns="experiment_id"), meta

    def load_dataset(self, ds_hash: str) -> dict[str, pd.DataFrame]:
        import io
        with self._conn() as c:
            row = c.execute("SELECT products_csv, sales_csv, purchase_orders_csv FROM datasets"
                            " WHERE hash=?", (ds_hash,)).fetchone()
        if row is None:
            raise KeyError(ds_hash)
        return {"products": pd.read_csv(io.StringIO(row[0])),
                "sales": pd.read_csv(io.StringIO(row[1])),
                "purchase_orders": pd.read_csv(io.StringIO(row[2]), keep_default_na=False)}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
