"""Tests unitaires et de cohérence du moteur, des scénarios et des politiques."""

import math
from dataclasses import replace

import numpy as np
import pytest

from mirror import validation
from mirror.config import ExperimentConfig, PolicySpec, ResolvedPolicy, ScenarioSpec, resolve_policy
from mirror.model import SkuWorld, World, simulate
from mirror.scenarios import _poisson_from_uniform, sample_world
from mirror.validation import _cfg, _product


# --- scénarios à résultat connu (chaque contrôle de validation.py devient un test) ---------

@pytest.mark.parametrize("check", [
    validation.check_no_stock_no_order,
    validation.check_infinite_stock,
    validation.check_deterministic_reorder_point,
    validation.check_base_stock_analytic,
    validation.check_demand_moments,
    validation.check_engine_vs_reference,
    validation.check_conservation,
    validation.check_monotone_safety,
    validation.check_reproducibility,
], ids=lambda f: f.__name__)
def test_known_result(check):
    for c in check():
        assert c["réussi"], c


# --- unités du moteur ------------------------------------------------------------------------

def _world(demand, lead_times, initial=0, disruption=None, **kw):
    w = SkuWorld(sku="A", demand=np.array(demand), lead_times=np.array(lead_times), price=10.0,
                 unit_cost=4.0, holding_cost_daily=0.1, order_cost=5.0, initial_stock=initial)
    return World(horizon=len(demand), skus=[w], disruption=disruption, **kw)


def test_order_arrives_after_lead_time_and_is_sellable_that_day():
    # s=0, Q=10, délai 2 : commande en fin de jour 0 (stock 0), vendable au jour 2.
    w = _world([5, 5, 5, 5], [2], initial=5)
    m, tr, orders = simulate(w, {"A": ResolvedPolicy("sQ", s=0, Q=10)}, trace=True)
    assert orders.iloc[0].to_dict() == {"sku": "A", "order_day": 0, "due_day": 2, "lead_time": 2, "qty": 10}
    assert tr["sales"].tolist() == [5, 0, 5, 5]
    assert tr["arrivals"].tolist() == [0, 0, 10, 0]


def test_sQ_orders_multiple_of_Q_when_far_below_s():
    w = _world([0, 0], [1], initial=0)
    _, _, orders = simulate(w, {"A": ResolvedPolicy("sQ", s=25, Q=10)}, trace=True)
    assert orders["qty"].iloc[0] == 30  # plus petit multiple de Q tel que position > s


def test_sS_orders_up_to_S_and_RS_only_on_review_days():
    w = _world([3] * 6, [10], initial=10)
    _, _, o = simulate(w, {"A": ResolvedPolicy("sS", s=7, S=20)}, trace=True)
    assert o.iloc[0]["order_day"] == 0 and o.iloc[0]["qty"] == 13
    _, _, o = simulate(w, {"A": ResolvedPolicy("RS", S=20, R=3)}, trace=True)
    assert o["order_day"].tolist() == [0, 3]


def test_disruption_postpones_deliveries():
    w = _world([0] * 10, [2], initial=0, disruption=(1, 6))
    _, _, o = simulate(w, {"A": ResolvedPolicy("sQ", s=0, Q=5)}, trace=True)
    assert o.iloc[0]["due_day"] == 6


def test_profit_identity_and_penalty():
    w = _world([4, 4, 4], [1], initial=6, stockout_penalty=2.0)
    m = simulate(w, {"A": ResolvedPolicy("sQ", s=-1, Q=1)})  # jamais de commande
    assert m["sales_units"] == 6 and m["lost_units"] == 6
    assert m["profit"] == pytest.approx(6 * 6 - 0.1 * (2 + 0 + 0) - 2.0 * 6)
    assert m["profit"] == pytest.approx(m["gross_margin"] - m["holding_cost"] - m["ordering_cost"] - m["penalty_cost"])


# --- politiques ------------------------------------------------------------------------------

def test_resolve_policy_formulas():
    p = _product(demand_mean=10.0, dispersion_k=None, lead_times=[2, 4], order_cost=20.0)
    r = resolve_policy(PolicySpec("x", "sQ", z=1.0), p)
    L, sL = 3.0, math.sqrt(2.0)
    ss = math.sqrt(L * 10 + 100 * sL**2)
    assert r.notes["P"] == L
    assert r.notes["safety_stock"] == pytest.approx(ss)
    assert r.s == round(30 + ss)
    assert r.Q == round(math.sqrt(2 * 20 * 10 / p.holding_cost_daily))
    rs = resolve_policy(PolicySpec("y", "RS", z=0.0, review_period=7), p)
    assert rs.R == 7 and rs.S == round(10 * (3 + 7 - 1))
    cov = resolve_policy(PolicySpec("c", "cover", reorder_days=7, order_days=21), p)
    assert (cov.kind, cov.s, cov.Q) == ("sQ", 70, 210)


def test_explicit_overrides():
    p = _product()
    r = resolve_policy(PolicySpec("x", "sS", z=2, s=5, S=50), p)
    assert (r.s, r.S) == (5, 50)


# --- scénarios et aléa -----------------------------------------------------------------------

def test_poisson_inverse_cdf_is_monotone_in_lambda():
    u = np.random.default_rng(0).random(5000)
    a, b = _poisson_from_uniform(np.full(5000, 5.0), u), _poisson_from_uniform(np.full(5000, 6.0), u)
    assert (b >= a).all()
    assert a.mean() == pytest.approx(5.0, abs=0.15)


def test_common_random_numbers_across_scenarios():
    p = _product(demand_mean=8.0, dispersion_k=None, lead_times=[2, 5])
    base = _cfg([p], ScenarioSpec("a", parameter_uncertainty=False), horizon=50)
    w1 = sample_world(base, ScenarioSpec("a", parameter_uncertainty=False), 3)
    w2 = sample_world(base, ScenarioSpec("b", parameter_uncertainty=False, demand_multiplier=1.3), 3)
    assert (w2.skus[0].demand >= w1.skus[0].demand).all()  # couplage monotone
    assert (w1.skus[0].lead_times == w2.skus[0].lead_times).all()  # délais identiques


def test_stress_multipliers_are_applied():
    p = _product(lead_times=[3])
    cfg = _cfg([p], ScenarioSpec("x"), horizon=20)
    w = sample_world(cfg, ScenarioSpec("x", lead_time_multiplier=2.0, unit_cost_multiplier=1.25,
                                       shock_start=5, shock_end=10, shock_multiplier=0.0), 0)
    assert (w.skus[0].lead_times == 6).all()
    assert w.skus[0].unit_cost == pytest.approx(5.0)
    assert (w.skus[0].demand[5:10] == 0).all()


def test_config_roundtrip_json():
    p = _product()
    cfg = ExperimentConfig("t", 1, 10, 30, 0, [p], [PolicySpec("a", "sQ", z=1)], [ScenarioSpec("s")])
    again = ExperimentConfig.from_json(cfg.to_json())
    assert again == cfg and again.hash() == cfg.hash()
