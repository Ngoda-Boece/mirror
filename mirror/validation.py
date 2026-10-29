"""Validation du modèle sur des cas dont le résultat est connu (MODEL.md §6).

Chaque contrôle renvoie : nom, attendu, obtenu, tolérance, réussite. Les mêmes contrôles
sont exécutés par pytest, par la CLI (`python -m mirror validate`) et par l'interface.
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from .config import ExperimentConfig, PolicySpec, ProductAssumptions, ResolvedPolicy, ScenarioSpec, resolve_policy
from .model import World, simulate
from .scenarios import sample_world


def reference_simulate(world: World, policies: dict[str, ResolvedPolicy]) -> dict:
    """Implémentation indépendante en boucle simple (sans SimPy) des mêmes règles.
    Sert à vérifier le moteur à événements discrets."""
    out = dict(profit=0.0, sales_units=0, lost_units=0, n_orders=0, holding_cost=0.0)
    for w in world.skus:
        pol = policies[w.sku]
        on_hand, pipeline, k = w.initial_stock, {}, 0
        for t in range(world.horizon):
            on_hand += pipeline.pop(t, 0)
            sold = min(on_hand, int(w.demand[t]))
            on_hand -= sold
            lost = int(w.demand[t]) - sold
            out["sales_units"] += sold
            out["lost_units"] += lost
            out["holding_cost"] += w.holding_cost_daily * on_hand
            out["profit"] += (w.price - w.unit_cost) * sold - w.holding_cost_daily * on_hand \
                - world.stockout_penalty * lost
            ip = on_hand + sum(pipeline.values())
            q = 0
            if pol.kind == "sQ" and ip <= pol.s:
                q = ((pol.s - ip) // pol.Q + 1) * pol.Q
            elif pol.kind == "sS" and ip <= pol.s:
                q = pol.S - ip
            elif pol.kind == "RS" and t % pol.R == 0:
                q = max(0, pol.S - ip)
            if q > 0:
                due = t + int(w.lead_times[k % len(w.lead_times)])
                if world.disruption and world.disruption[0] <= due < world.disruption[1]:
                    due = world.disruption[1]
                pipeline[due] = pipeline.get(due, 0) + q
                k += 1
                out["n_orders"] += 1
                out["profit"] -= w.order_cost
    return out


def _product(**kw) -> ProductAssumptions:
    base = dict(sku="TEST", name="test", price=10.0, unit_cost=4.0, holding_rate_annual=0.365,
                order_cost=20.0, initial_stock=0, demand_mean=10.0, demand_mean_se=0.0,
                dispersion_k=None, weekday_factors=[1.0] * 7, lead_times=[3])
    base.update(kw)
    return ProductAssumptions(**base)


def _cfg(products, scen: ScenarioSpec, horizon=100, n=1, seed=1) -> ExperimentConfig:
    return ExperimentConfig(name="validation", seed=seed, n_scenarios=n, horizon_days=horizon,
                            start_weekday=0, products=products, policies=[], scenarios=[scen])


def _check(name, expected, obtained, tol, description) -> dict:
    ok = abs(obtained - expected) <= tol
    return {"contrôle": name, "description": description, "attendu": expected,
            "obtenu": obtained, "tolérance": tol, "réussi": bool(ok)}


def check_no_stock_no_order() -> list[dict]:
    p = _product(initial_stock=0)
    cfg = _cfg([p], ScenarioSpec("det", deterministic=True, fixed_lead_time=3))
    pol = {"TEST": ResolvedPolicy("sQ", s=-10**9, Q=1)}  # ne commande jamais
    m = simulate(sample_world(cfg, cfg.scenarios[0], 0), pol)
    d = "Stock nul et aucune commande : ventes nulles, taux de service 0, profit 0."
    return [_check("stock nul — ventes", 0, m["sales_units"], 0, d),
            _check("stock nul — taux de service", 0.0, m["fill_rate"], 0, d),
            _check("stock nul — profit", 0.0, m["profit"], 1e-9, d)]


def check_infinite_stock() -> list[dict]:
    T, d, I0 = 100, 10, 5000
    p = _product(initial_stock=I0)
    cfg = _cfg([p], ScenarioSpec("det", deterministic=True, fixed_lead_time=3), horizon=T)
    pol = {"TEST": ResolvedPolicy("sQ", s=-10**9, Q=1)}
    m = simulate(sample_world(cfg, cfg.scenarios[0], 0), pol)
    # Stock fin du jour t = I0 - d (t+1) ; somme = T I0 - d T (T+1) / 2
    holding = p.holding_cost_daily * (T * I0 - d * T * (T + 1) / 2)
    desc = "Stock initial très grand, demande constante 10/j : tout est servi, coût de possession exact."
    return [_check("stock infini — taux de service", 1.0, m["fill_rate"], 0, desc),
            _check("stock infini — chiffre d'affaires", p.price * d * T, m["revenue"], 1e-6, desc),
            _check("stock infini — coût de possession", holding, m["holding_cost"], 1e-6, desc)]


def check_deterministic_reorder_point() -> list[dict]:
    """Demande constante d, délai L, stock initial I0 (calculs à la main, MODEL.md §6).

    Le stock de fin du jour k vaut I0 - d(k+1) ; la première commande part le jour
    t0 = (I0 - s)/d - 1. Commandée en fin de jour t, elle est vendable au jour t+L :
    le stock restant (s) doit couvrir les L-1 jours intermédiaires.
      - s = d*L      : aucune rupture ; cycle de Q/d jours.
      - s = d*(L-2)  : le jour t0+L-1 est sans stock (d unités perdues), puis un
                       nouveau cycle de L + (Q-s)/d - 1 jours.
    """
    T, d, L, Q = 120, 10, 3, 60
    I0 = Q + d * L
    p = _product(initial_stock=I0, lead_times=[L])
    cfg = _cfg([p], ScenarioSpec("det", deterministic=True, fixed_lead_time=L), horizon=T)
    w = sample_world(cfg, cfg.scenarios[0], 0)

    s_ok = d * L
    ok = simulate(w, {"TEST": ResolvedPolicy("sQ", s=s_ok, Q=Q)})
    t0 = (I0 - s_ok) // d - 1
    n_orders = (T - 1 - t0) // (Q // d) + 1

    s_low = d * (L - 2)
    low = simulate(w, {"TEST": ResolvedPolicy("sQ", s=s_low, Q=Q)})
    t0 = (I0 - s_low) // d - 1
    cycle = L + (Q - s_low) // d - 1
    lost_days = len(range(t0 + L - 1, T, cycle))

    desc = f"Demande constante {d}/j, délai {L} j, Q = {Q}, stock initial {I0}, {T} jours."
    return [_check("s = d·L — ventes perdues", 0, ok["lost_units"], 0, desc + " Aucune rupture attendue."),
            _check("s = d·L — nb de commandes", n_orders, ok["n_orders"], 0, desc),
            _check("s = d·(L-2) — ventes perdues", d * lost_days, low["lost_units"], 0,
                   desc + " Un jour sans stock par cycle.")]


def check_base_stock_analytic(n_worlds: int = 2000, seed: int = 7) -> list[dict]:
    """Revue quotidienne, délai 1 jour, recomplètement à S, demande Poisson(lambda) :
    chaque matin le stock vaut S, donc taux de service = E[min(D,S)] / lambda (exact)."""
    lam, S, T = 10.0, 12, 60
    pmf = [math.exp(-lam) * lam**k / math.factorial(k) for k in range(S)]
    e_min = sum(k * pk for k, pk in enumerate(pmf)) + S * (1 - sum(pmf))
    expected = e_min / lam
    p = _product(initial_stock=S, demand_mean=lam, lead_times=[1])
    cfg = _cfg([p], ScenarioSpec("pois", parameter_uncertainty=False, fixed_lead_time=1),
               horizon=T, n=n_worlds, seed=seed)
    pol = {"TEST": ResolvedPolicy("RS", S=S, R=1)}
    sales = dem = 0
    for n in range(n_worlds):
        m = simulate(sample_world(cfg, cfg.scenarios[0], n), pol)
        sales += m["sales_units"]
        dem += m["demand_units"]
    obtained = sales / dem
    # Tolérance : 4 erreurs-types (borne grossière var(min(D,S)) <= var(D) = lambda)
    tol = 4 * math.sqrt(lam / (n_worlds * T)) / lam
    return [_check("stock de base — taux de service analytique", round(expected, 6), round(obtained, 6),
                   round(tol, 6), f"Poisson(10), S = 12, délai 1 j, {n_worlds} mondes x {T} j.")]


def check_demand_moments(n_worlds: int = 1000, seed: int = 3) -> list[dict]:
    """La demande simulée a la moyenne mu et la variance mu + mu^2/k attendues."""
    mu, k, T = 8.0, 4.0, 90
    p = _product(demand_mean=mu, dispersion_k=k, initial_stock=10**6)
    cfg = _cfg([p], ScenarioSpec("nb", parameter_uncertainty=False), horizon=T, n=n_worlds, seed=seed)
    draws = np.concatenate([sample_world(cfg, cfg.scenarios[0], n).skus[0].demand for n in range(n_worlds)])
    var_th = mu + mu * mu / k
    N = len(draws)
    return [_check("demande — moyenne", mu, round(float(draws.mean()), 4),
                   round(4 * math.sqrt(var_th / N), 4), f"Binomiale négative mu=8, k=4, {N} jours simulés."),
            _check("demande — variance", var_th, round(float(draws.var()), 4), round(0.05 * var_th, 4),
                   "Variance théorique mu + mu²/k = 24 (tolérance 5 %).")]


def check_engine_vs_reference(n_cases: int = 40, seed: int = 11) -> list[dict]:
    """Le moteur SimPy et l'implémentation de référence donnent exactement les mêmes résultats."""
    rng = np.random.default_rng(seed)
    max_err = 0.0
    for i in range(n_cases):
        p = _product(initial_stock=int(rng.integers(0, 80)), demand_mean=float(rng.uniform(2, 15)),
                     dispersion_k=float(rng.uniform(1, 10)), lead_times=[int(x) for x in rng.integers(1, 9, 4)])
        scen = ScenarioSpec("x", disruption_start=20 if i % 3 == 0 else None, disruption_end=35)
        cfg = replace(_cfg([p, replace(p, sku="TEST2")], scen, horizon=80, seed=seed), stockout_penalty=i % 2 * 1.5)
        spec = [PolicySpec("a", "sQ", z=1.0), PolicySpec("b", "sS", z=0.5),
                PolicySpec("c", "RS", z=1.5, review_period=int(rng.integers(1, 8)))][i % 3]
        pols = {q.sku: resolve_policy(spec, q) for q in cfg.products}
        w = sample_world(cfg, scen, i)
        a, b = simulate(w, pols), reference_simulate(w, pols)
        for key in ("profit", "sales_units", "lost_units", "n_orders", "holding_cost"):
            max_err = max(max_err, abs(a[key] - b[key]))
    return [_check("moteur SimPy = référence", 0.0, max_err, 1e-6,
                   f"Écart absolu maximal sur {n_cases} cas aléatoires (3 types de politique, ruptures fournisseur).")]


def check_conservation(n_worlds: int = 50) -> list[dict]:
    """Stock initial + reçu - vendu = stock final, pour chaque monde."""
    p = _product(demand_mean=9.0, dispersion_k=3.0, initial_stock=40, lead_times=[2, 4, 6])
    cfg = _cfg([p], ScenarioSpec("x"), horizon=120, n=n_worlds)
    pol = {"TEST": resolve_policy(PolicySpec("a", "sQ", z=1.0), p)}
    worst = 0
    for n in range(n_worlds):
        m = simulate(sample_world(cfg, cfg.scenarios[0], n), pol)
        worst = max(worst, abs(m["initial_stock"] + m["received_units"] - m["sales_units"] - m["final_stock"]))
        worst = max(worst, abs(m["demand_units"] - m["sales_units"] - m["lost_units"]))
    return [_check("conservation des stocks et de la demande", 0, worst, 0,
                   f"Écart maximal sur {n_worlds} mondes : stock et demande se conservent exactement.")]


def check_monotone_safety(n_worlds: int = 200) -> list[dict]:
    """Avec des nombres aléatoires communs, augmenter z ne diminue pas le service moyen."""
    p = _product(demand_mean=9.0, dispersion_k=3.0, initial_stock=60, lead_times=[2, 4, 6])
    cfg = _cfg([p], ScenarioSpec("x"), horizon=120, n=n_worlds)
    fills = []
    for z in (0.0, 1.0, 2.0, 3.0):
        pol = {"TEST": resolve_policy(PolicySpec("a", "sQ", z=z), p)}
        fills.append(np.mean([simulate(sample_world(cfg, cfg.scenarios[0], n), pol)["fill_rate"]
                              for n in range(n_worlds)]))
    violations = sum(1 for a, b in zip(fills, fills[1:]) if b < a - 1e-9)
    return [_check("service croissant avec z", 0, violations, 0,
                   "Taux de service moyen pour z = 0, 1, 2, 3 : " + ", ".join(f"{f:.3f}" for f in fills))]


def check_reproducibility() -> list[dict]:
    p = _product(demand_mean=9.0, dispersion_k=3.0, demand_mean_se=0.5, initial_stock=40, lead_times=[2, 4, 6])
    cfg = _cfg([p], ScenarioSpec("x"), horizon=60, seed=123)
    pol = {"TEST": resolve_policy(PolicySpec("a", "sQ", z=1.0), p)}
    a = simulate(sample_world(cfg, cfg.scenarios[0], 5), pol)["profit"]
    b = simulate(sample_world(cfg, cfg.scenarios[0], 5), pol)["profit"]
    c = simulate(sample_world(replace(cfg, seed=124), cfg.scenarios[0], 5), pol)["profit"]
    return [_check("même graine => même résultat", 0.0, abs(a - b), 0, "Deux exécutions, graine 123."),
            _check("graine différente => résultat différent", 1.0, float(a != c), 0, "Graines 123 et 124.")]


def run_all(fast: bool = False) -> list[dict]:
    checks = []
    checks += check_no_stock_no_order()
    checks += check_infinite_stock()
    checks += check_deterministic_reorder_point()
    checks += check_base_stock_analytic(n_worlds=500 if fast else 2000)
    checks += check_demand_moments(n_worlds=300 if fast else 1000)
    checks += check_engine_vs_reference(n_cases=15 if fast else 40)
    checks += check_conservation()
    checks += check_monotone_safety(n_worlds=80 if fast else 200)
    checks += check_reproducibility()
    return checks
