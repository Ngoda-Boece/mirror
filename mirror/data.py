"""Couche « données observées » : jeu de démonstration fictif, import CSV, estimation.

Format attendu (3 fichiers CSV, voir README) :
  products.csv        sku, name, price, unit_cost, holding_rate_annual, order_cost, initial_stock
  sales.csv           date, sku, units_sold, stock_end
  purchase_orders.csv sku, order_date, receipt_date, qty   (receipt_date vide = en cours)

Les ventes observées sont CENSURÉES par les ruptures : un jour où le stock de fin de
journée vaut 0, la demande réelle a pu dépasser les ventes. L'estimation de la demande
exclut ces jours (MODEL.md §4).
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .config import PolicySpec, ProductAssumptions, ScenarioSpec, ExperimentConfig, resolve_policy
from .model import simulate
from .scenarios import sample_world

FILES = {"products": "products.csv", "sales": "sales.csv", "purchase_orders": "purchase_orders.csv"}
REQUIRED = {
    "products": ["sku", "name", "price", "unit_cost", "holding_rate_annual", "order_cost",
                 "initial_stock"],
    "sales": ["date", "sku", "units_sold", "stock_end"],
    "purchase_orders": ["sku", "order_date", "receipt_date", "qty"],
}

# Paramètres VRAIS du jeu de démonstration. Ils servent uniquement à générer l'historique
# fictif et à vérifier que l'estimation les retrouve ; le reste de l'application ne voit
# que les données observées.
DEMO_TRUTH = [
    dict(sku="TSHIRT-BIO", name="T-shirt coton bio", price=25.0, unit_cost=9.0,
         holding_rate_annual=0.25, order_cost=40.0, demand_mean=12.0, dispersion_k=8.0,
         weekday_factors=[0.85, 0.85, 0.9, 0.95, 1.1, 1.25, 1.1], lead_times=[4, 5, 5, 6, 7]),
    dict(sku="MUG-CERAM", name="Mug céramique", price=14.0, unit_cost=4.5,
         holding_rate_annual=0.25, order_cost=30.0, demand_mean=7.0, dispersion_k=5.0,
         weekday_factors=[0.9, 0.9, 0.95, 1.0, 1.05, 1.15, 1.05], lead_times=[3, 3, 4, 4, 5]),
    dict(sku="SAC-TOILE", name="Sac en toile", price=19.0, unit_cost=6.0,
         holding_rate_annual=0.25, order_cost=60.0, demand_mean=4.0, dispersion_k=3.0,
         weekday_factors=[0.9, 0.9, 0.9, 1.0, 1.1, 1.2, 1.0], lead_times=[6, 7, 8, 9, 12]),
]
DEMO_START = "2025-01-01"
DEMO_HISTORY_DAYS = 365


def generate_demo_dataset(seed: int = 2025) -> tuple[dict[str, pd.DataFrame], dict]:
    """Génère un historique FICTIF d'un an, produit par le moteur MIRROR lui-même avec la
    « politique actuelle » (7 jours de couverture / 21 jours commandés)."""
    products = [ProductAssumptions(
        sku=t["sku"], name=t["name"], price=t["price"], unit_cost=t["unit_cost"],
        holding_rate_annual=t["holding_rate_annual"], order_cost=t["order_cost"],
        initial_stock=int(t["demand_mean"] * 20), demand_mean=t["demand_mean"],
        demand_mean_se=0.0, dispersion_k=t["dispersion_k"],
        weekday_factors=t["weekday_factors"], lead_times=t["lead_times"], source="vérité démo",
    ) for t in DEMO_TRUTH]
    start = pd.Timestamp(DEMO_START)
    cfg = ExperimentConfig(
        name="génération historique démo", seed=seed, n_scenarios=1,
        horizon_days=DEMO_HISTORY_DAYS, start_weekday=start.weekday(), products=products,
        policies=[PolicySpec("actuelle", "cover", reorder_days=7, order_days=21)],
        scenarios=[ScenarioSpec("historique", parameter_uncertainty=False)])
    world = sample_world(cfg, cfg.scenarios[0], 0)
    pols = {p.sku: resolve_policy(cfg.policies[0], p) for p in products}
    _, daily, orders = simulate(world, pols, trace=True)

    dates = start + pd.to_timedelta(daily["day"], unit="D")
    sales = pd.DataFrame({"date": dates.dt.strftime("%Y-%m-%d"), "sku": daily["sku"],
                          "units_sold": daily["sales"], "stock_end": daily["stock_end"]})
    received = orders["due_day"] < DEMO_HISTORY_DAYS
    po = pd.DataFrame({
        "sku": orders["sku"],
        "order_date": (start + pd.to_timedelta(orders["order_day"], unit="D")).dt.strftime("%Y-%m-%d"),
        "receipt_date": np.where(
            received,
            (start + pd.to_timedelta(orders["due_day"], unit="D")).dt.strftime("%Y-%m-%d"), ""),
        "qty": orders["qty"],
    })
    # Stock de départ de la projection : stock de fin d'historique + commandes en cours
    # (simplification V1 : les commandes en cours sont supposées reçues au jour 0).
    last = daily[daily["day"] == DEMO_HISTORY_DAYS - 1].set_index("sku")
    prod = pd.DataFrame([{
        "sku": p.sku, "name": p.name, "price": p.price, "unit_cost": p.unit_cost,
        "holding_rate_annual": p.holding_rate_annual, "order_cost": p.order_cost,
        "initial_stock": int(last.loc[p.sku, "stock_end"] + last.loc[p.sku, "on_order"]),
    } for p in products])
    truth = {"seed": seed, "products": DEMO_TRUTH,
             "true_demand_units": daily.groupby("sku")["demand"].sum().to_dict(),
             "true_lost_units": daily.groupby("sku")["lost"].sum().to_dict()}
    return {"products": prod, "sales": sales, "purchase_orders": po}, truth


def validate_dataset(ds: dict[str, pd.DataFrame]) -> list[str]:
    """Contrôles de cohérence des données importées. Liste vide = données acceptées."""
    errors = []
    for key, cols in REQUIRED.items():
        if key not in ds:
            errors.append(f"fichier manquant : {FILES[key]}")
            continue
        missing = [c for c in cols if c not in ds[key].columns]
        if missing:
            errors.append(f"{FILES[key]} : colonnes manquantes {missing}")
    if errors:
        return errors
    p, s, po = ds["products"], ds["sales"], ds["purchase_orders"]
    if p["sku"].duplicated().any():
        errors.append("products.csv : SKU en double")
    if p.empty or s.empty:
        return errors + ["products.csv ou sales.csv : aucune ligne"]
    unreadable = False
    for key, df, cols in (("products", p, ["price", "unit_cost", "holding_rate_annual", "order_cost", "initial_stock"]),
                          ("sales", s, ["units_sold", "stock_end"])):
        for c in cols:
            values = pd.to_numeric(df[c], errors="coerce")
            if values.isna().any():
                errors.append(f"{FILES[key]} : valeurs manquantes ou illisibles dans {c}")
                unreadable = True
            elif (values < 0).any():
                errors.append(f"{FILES[key]} : nombres négatifs dans {c}")
    if unreadable:  # les contrôles suivants supposent des nombres
        return errors
    if (p["price"] <= p["unit_cost"]).any():
        errors.append("products.csv : prix <= coût pour au moins un produit (marge nulle/négative)")
    unknown = set(s["sku"]) - set(p["sku"])
    if unknown:
        errors.append(f"sales.csv : SKU inconnus {sorted(unknown)}")
    if pd.to_datetime(s["date"], errors="coerce").isna().any():
        errors.append("sales.csv : dates illisibles")
    if s.duplicated(["date", "sku"]).any():
        errors.append("sales.csv : plusieurs lignes pour un même (date, sku)")
    rec = po[po["receipt_date"].notna() & (po["receipt_date"].astype(str) != "")]
    ordered, received = (pd.to_datetime(rec[c], errors="coerce", format="mixed") for c in ("order_date", "receipt_date"))
    if ordered.isna().any() or received.isna().any():
        errors.append("purchase_orders.csv : dates illisibles")
    if ((received - ordered).dt.days < 1).any():
        errors.append("purchase_orders.csv : délai de livraison < 1 jour")
    for sku in p["sku"]:
        if (rec["sku"] == sku).sum() == 0:
            errors.append(f"purchase_orders.csv : aucun délai observé pour {sku}")
        if ((s["sku"] == sku) & (s["stock_end"] > 0)).sum() < 2:
            errors.append(f"sales.csv : moins de 2 jours de vente sans rupture pour {sku}, demande impossible à estimer")
    return errors


def dataset_warnings(ds: dict[str, pd.DataFrame]) -> list[str]:
    """Données acceptées mais qui peuvent fausser l'estimation (à appeler après validate_dataset)."""
    out = []
    dates = pd.to_datetime(ds["sales"]["date"])
    span = (dates.max() - dates.min()).days + 1
    for sku, g in ds["sales"].groupby("sku"):
        missing = span - len(g)
        if missing:
            out.append(f"sales.csv : {missing} jour(s) sans ligne pour {sku} sur {span}. Si ce sont des jours sans "
                       "vente, ajoutez-les avec units_sold = 0 : sinon la demande est surestimée.")
    return out


def load_dataset_csv(folder: str | Path) -> dict[str, pd.DataFrame]:
    folder = Path(folder)
    absent = [f for f in FILES.values() if not (folder / f).is_file()]
    if absent:
        raise FileNotFoundError(f"fichier(s) absent(s) de {folder} : {', '.join(absent)}")
    return {k: pd.read_csv(folder / f, keep_default_na=False if k == "purchase_orders" else True)
            for k, f in FILES.items()}


def save_dataset_csv(ds: dict[str, pd.DataFrame], folder: str | Path) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for k, f in FILES.items():
        ds[k].to_csv(folder / f, index=False)


def dataset_hash(ds: dict[str, pd.DataFrame]) -> str:
    h = hashlib.sha256()
    for k in sorted(FILES):
        h.update(ds[k].to_csv(index=False).encode("utf-8"))
    return h.hexdigest()[:16]


def estimate_assumptions(ds: dict[str, pd.DataFrame]) -> tuple[list[ProductAssumptions], pd.DataFrame]:
    """Estime les hypothèses de planification à partir des données observées.

    - demande moyenne mu : moyenne des ventes sur les jours SANS rupture (stock_end > 0) ;
    - erreur standard : écart-type / sqrt(n) ;
    - saisonnalité hebdomadaire : moyenne par jour de semaine / moyenne globale ;
    - dispersion k (méthode des moments) : Var = mu + mu^2/k, sur la série désaisonnalisée ;
    - délais : échantillon empirique des commandes reçues.
    Retourne aussi un tableau de diagnostic (dont l'estimation naïve, biaisée).
    """
    sales = ds["sales"].copy()
    sales["date"] = pd.to_datetime(sales["date"])
    sales["weekday"] = sales["date"].dt.weekday
    po = ds["purchase_orders"]
    po = po[po["receipt_date"].notna() & (po["receipt_date"].astype(str) != "")]
    po_lt = (pd.to_datetime(po["receipt_date"]) - pd.to_datetime(po["order_date"])).dt.days

    out, report = [], []
    for _, row in ds["products"].iterrows():
        s = sales[sales["sku"] == row["sku"]]
        ok = s[s["stock_end"] > 0]
        mu = float(ok["units_sold"].mean())
        n = len(ok)
        by_wd = ok.groupby("weekday")["units_sold"].mean().reindex(range(7))
        wf = (by_wd / by_wd.mean()).fillna(1.0)
        wf = (wf / wf.mean()).round(4).tolist()
        deseason = ok["units_sold"] / ok["weekday"].map(dict(enumerate(wf)))
        var = float(deseason.var(ddof=1))
        k = mu * mu / (var - mu) if var > mu * 1.0001 else None
        lts = sorted(int(x) for x in po_lt[po["sku"] == row["sku"]])
        out.append(ProductAssumptions(
            sku=row["sku"], name=row["name"], price=float(row["price"]),
            unit_cost=float(row["unit_cost"]), holding_rate_annual=float(row["holding_rate_annual"]),
            order_cost=float(row["order_cost"]), initial_stock=int(row["initial_stock"]),
            demand_mean=round(mu, 4), demand_mean_se=round(float(ok["units_sold"].std(ddof=1)) / math.sqrt(n), 4),
            dispersion_k=None if k is None else round(k, 3), weekday_factors=wf, lead_times=lts,
        ))
        report.append({
            "sku": row["sku"], "jours observés": len(s), "jours en rupture (exclus)": len(s) - n,
            "demande moyenne naïve (tous jours)": round(float(s["units_sold"].mean()), 3),
            "demande moyenne estimée (jours sans rupture)": round(mu, 3),
            "erreur standard": round(float(ok["units_sold"].std(ddof=1)) / math.sqrt(n), 3),
            "dispersion k": None if k is None else round(k, 2),
            "délai moyen (j)": round(float(np.mean(lts)), 2), "délai min-max (j)": f"{min(lts)}-{max(lts)}",
            "nb délais observés": len(lts),
        })
    return out, pd.DataFrame(report)
