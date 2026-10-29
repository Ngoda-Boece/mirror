"""Modèle explicite de la boutique : moteur de simulation à événements discrets (SimPy).

Le moteur est DÉTERMINISTE à monde fixé : tout l'aléa est tiré à l'avance dans un
`World` (voir scenarios.py). Cela permet d'utiliser des nombres aléatoires communs
(mêmes demandes et mêmes délais pour toutes les politiques comparées).

Convention temporelle (MODEL.md §2) :
  - temps entier t       : livraisons dues au jour t (début de journée) ;
  - temps t + 0.5        : demande du jour t, ventes, puis revue et éventuelle commande.
Une commande passée au jour t avec un délai L arrive au temps t + L, donc est vendable
dès le jour t + L.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import simpy

from .config import ResolvedPolicy

METRICS = [
    "profit",
    "revenue",
    "gross_margin",
    "holding_cost",
    "ordering_cost",
    "penalty_cost",
    "demand_units",
    "sales_units",
    "lost_units",
    "fill_rate",
    "stockout_days",
    "avg_inventory_value",
    "n_orders",
]


@dataclass
class SkuWorld:
    """Réalisations aléatoires et paramètres économiques « réels » d'un produit."""

    sku: str
    demand: np.ndarray  # demande par jour (entiers >= 0), longueur = horizon
    lead_times: np.ndarray  # délai de la k-ième commande (entiers >= 1)
    price: float
    unit_cost: float
    holding_cost_daily: float
    order_cost: float
    initial_stock: int


@dataclass
class World:
    horizon: int
    skus: list[SkuWorld]
    disruption: tuple[int, int] | None = None  # [début, fin) sans livraison
    stockout_penalty: float = 0.0


class _SkuState:
    def __init__(self, w: SkuWorld):
        self.w = w
        self.on_hand = int(w.initial_stock)
        self.on_order = 0
        self.n_orders = 0
        self.received = 0
        self.arrivals_today = 0


def _order_quantity(pol: ResolvedPolicy, t: int, position: int) -> int:
    if pol.kind == "sQ":
        if position <= pol.s:
            n = (pol.s - position) // pol.Q + 1  # plus petit n tel que position + nQ > s
            return n * pol.Q
        return 0
    if pol.kind == "sS":
        return pol.S - position if position <= pol.s else 0
    if pol.kind == "RS":
        return max(0, pol.S - position) if t % pol.R == 0 else 0
    raise ValueError(pol.kind)


def simulate(world: World, policies: dict[str, ResolvedPolicy], trace: bool = False):
    """Simule un monde sous une politique (une `ResolvedPolicy` par SKU).

    Retourne un dict de métriques agrégées sur tous les produits ; avec trace=True,
    retourne (métriques, DataFrame journalier par SKU, DataFrame des commandes).
    """
    env = simpy.Environment()
    states = [_SkuState(w) for w in world.skus]
    T = world.horizon
    tot = dict.fromkeys(
        ["revenue", "gross_margin", "holding_cost", "ordering_cost", "penalty_cost",
         "demand_units", "sales_units", "lost_units", "stockout_days", "inv_value_sum",
         "n_orders"], 0.0)
    rows, orders = [], []

    def deliver(st: _SkuState, qty: int, due: int):
        yield env.timeout(due - env.now)
        st.on_hand += qty
        st.on_order -= qty
        st.received += qty
        st.arrivals_today += qty

    def days():
        yield env.timeout(0.5)
        for t in range(T):
            for st in states:
                w = st.w
                pol = policies[w.sku]
                start = st.on_hand
                d = int(w.demand[t])
                sold = min(start, d)
                lost = d - sold
                st.on_hand -= sold
                tot["revenue"] += w.price * sold
                tot["gross_margin"] += (w.price - w.unit_cost) * sold
                tot["holding_cost"] += w.holding_cost_daily * st.on_hand
                tot["inv_value_sum"] += w.unit_cost * st.on_hand
                tot["penalty_cost"] += world.stockout_penalty * lost
                tot["demand_units"] += d
                tot["sales_units"] += sold
                tot["lost_units"] += lost
                tot["stockout_days"] += lost > 0

                position = st.on_hand + st.on_order
                qty = _order_quantity(pol, t, position)
                if qty > 0:
                    lt = int(w.lead_times[st.n_orders % len(w.lead_times)])
                    due = t + lt
                    if world.disruption and world.disruption[0] <= due < world.disruption[1]:
                        due = world.disruption[1]
                    st.on_order += qty
                    st.n_orders += 1
                    tot["ordering_cost"] += w.order_cost
                    tot["n_orders"] += 1
                    env.process(deliver(st, qty, due))
                    if trace:
                        orders.append({"sku": w.sku, "order_day": t, "due_day": due,
                                       "lead_time": due - t, "qty": qty})
                if trace:
                    rows.append({"day": t, "sku": w.sku, "arrivals": st.arrivals_today,
                                 "stock_start": start, "demand": d, "sales": sold,
                                 "lost": lost, "stock_end": st.on_hand,
                                 "on_order": st.on_order, "order_qty": qty})
                st.arrivals_today = 0
            yield env.timeout(1)

    env.process(days())
    env.run(until=T)

    m = {
        "revenue": tot["revenue"],
        "gross_margin": tot["gross_margin"],
        "holding_cost": tot["holding_cost"],
        "ordering_cost": tot["ordering_cost"],
        "penalty_cost": tot["penalty_cost"],
        "profit": tot["gross_margin"] - tot["holding_cost"] - tot["ordering_cost"]
        - tot["penalty_cost"],
        "demand_units": tot["demand_units"],
        "sales_units": tot["sales_units"],
        "lost_units": tot["lost_units"],
        "fill_rate": tot["sales_units"] / tot["demand_units"] if tot["demand_units"] else 1.0,
        "stockout_days": tot["stockout_days"],
        "avg_inventory_value": tot["inv_value_sum"] / max(1, T),  # valeur totale moyenne
        "n_orders": tot["n_orders"],
        # Grandeurs de contrôle (conservation des stocks)
        "initial_stock": sum(st.w.initial_stock for st in states),
        "received_units": sum(st.received for st in states),
        "final_stock": sum(st.on_hand for st in states),
        "final_on_order": sum(st.on_order for st in states),
    }
    if trace:
        return m, pd.DataFrame(rows), pd.DataFrame(
            orders, columns=["sku", "order_day", "due_day", "lead_time", "qty"])
    return m
