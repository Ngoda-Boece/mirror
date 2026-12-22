"""Tirage des mondes simulés et catalogues standard (hypothèses de demande, stress, politiques).

Reproductibilité : le monde n°n est tiré avec `np.random.default_rng([seed, n])`,
indépendamment du scénario et de la politique. Le même n fournit donc les mêmes flux
aléatoires sous toutes les politiques et tous les scénarios (nombres aléatoires communs),
ce qui rend les comparaisons appariées.
"""

from __future__ import annotations

import numpy as np

from .config import ExperimentConfig, PolicySpec, ProductAssumptions, ScenarioSpec
from .model import SkuWorld, World

MAX_DAILY_DEMAND = 700.0


def demand_means(p: ProductAssumptions, scen: ScenarioSpec, level: float,
                 horizon: int, start_weekday: int) -> np.ndarray:
    """mu_t = level * m_scenario * f_weekday(t) * choc(t)   (MODEL.md §1)."""
    t = np.arange(horizon)
    wf = np.asarray(p.weekday_factors, dtype=float)[(start_weekday + t) % 7]
    mu = level * scen.demand_multiplier * wf
    if scen.shock_start is not None:
        end = scen.shock_end if scen.shock_end is not None else horizon
        mu = np.where((t >= scen.shock_start) & (t < end), mu * scen.shock_multiplier, mu)
    return mu


def sample_world(cfg: ExperimentConfig, scen: ScenarioSpec, n: int) -> World:
    rng = np.random.default_rng([cfg.seed, n])
    T = cfg.horizon_days
    skus = []
    for p in cfg.products:
        # Les tirages sont toujours consommés dans le même ordre (alignement des flux).
        eps = rng.standard_normal()
        # Le gamma utilise un sous-flux : son nombre de tirages internes dépend de k
        # (rejet), il ne doit pas décaler les flux suivants.
        gamma_rng = np.random.default_rng(rng.integers(0, 2**63 - 1))
        u_pois = rng.random(T)
        u_lt = rng.random(T)

        level = p.demand_mean
        if scen.parameter_uncertainty and not scen.deterministic:
            level = max(0.01 * p.demand_mean, p.demand_mean + p.demand_mean_se * eps)
        mu = demand_means(p, scen, level, T, cfg.start_weekday)

        if scen.deterministic:
            demand = np.rint(mu).astype(int)
        else:
            k = p.dispersion_k
            if k is not None:
                k = k / scen.dispersion_multiplier
                # Mélange gamma-Poisson : lambda ~ Gamma(k, mu/k) => D ~ BinNeg(moyenne mu)
                lam = mu * gamma_rng.standard_gamma(k, size=T) / k
            else:
                lam = mu
            demand = _poisson_from_uniform(lam, u_pois)

        if scen.fixed_lead_time is not None:
            lts = np.full(T, int(scen.fixed_lead_time))
        else:
            sample = np.sort(np.asarray(p.lead_times, dtype=float))
            idx = np.minimum((u_lt * len(sample)).astype(int), len(sample) - 1)
            lts = sample[idx] * scen.lead_time_multiplier + scen.lead_time_shift
            lts = np.maximum(1, np.rint(lts)).astype(int)

        skus.append(SkuWorld(
            sku=p.sku,
            demand=demand,
            lead_times=lts,
            price=p.price * scen.price_multiplier,
            unit_cost=p.unit_cost * scen.unit_cost_multiplier,
            holding_cost_daily=p.holding_cost_daily * scen.holding_multiplier,
            order_cost=p.order_cost * scen.order_cost_multiplier,
            initial_stock=p.initial_stock,
        ))
    disruption = None
    if scen.disruption_start is not None:
        disruption = (scen.disruption_start,
                      scen.disruption_end if scen.disruption_end is not None else T)
    return World(horizon=T, skus=skus, disruption=disruption,
                 stockout_penalty=cfg.stockout_penalty)


def _poisson_from_uniform(lam: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Inversion de la fonction de répartition de Poisson (vectorisée).

    Une même uniforme u donne une demande croissante en lambda : les scénarios
    « demande +x% » sont ainsi couplés de façon monotone au scénario de référence.
    """
    lam = np.asarray(lam, dtype=float)
    if not np.isfinite(lam).all() or (lam > MAX_DAILY_DEMAND).any():
        # exp(-lam) vaut 0 au-delà d'environ 745 : l'inversion renverrait 10 000 unités sans le dire.
        raise ValueError(f"demande journalière hors du domaine du modèle (max {MAX_DAILY_DEMAND:.0f} "
                         f"unités/jour, obtenu {np.max(lam):.0f}) : résultats non fiables, simulation arrêtée")
    k = np.zeros(lam.shape, dtype=int)
    p = np.exp(-lam)
    cdf = p.copy()
    active = u > cdf
    # Au-delà de lambda grand, l'inversion directe reste exacte mais plus longue ;
    # les demandes de la boutique (quelques dizaines d'unités/jour) restent rapides.
    while active.any():
        k[active] += 1
        p[active] *= lam[active] / k[active]
        cdf[active] += p[active]
        active = active & (u > cdf) & (k < 10_000)
    return k


# --------------------------------------------------------------------------- catalogues

def demand_hypotheses() -> list[ScenarioSpec]:
    return [
        ScenarioSpec("référence", "Demande conforme aux estimations (avec incertitude d'estimation)."),
        ScenarioSpec("croissance +20 %", "Demande moyenne 20 % au-dessus de l'estimation.",
                     demand_multiplier=1.2),
        ScenarioSpec("baisse -20 %", "Demande moyenne 20 % en dessous de l'estimation.",
                     demand_multiplier=0.8),
        ScenarioSpec("volatilité x2", "Sur-dispersion doublée (variance excédentaire x2).",
                     dispersion_multiplier=2.0),
    ]


def stress_scenarios(horizon: int) -> list[ScenarioSpec]:
    a, b = horizon // 6, horizon // 6 + 21
    return [
        ScenarioSpec("stress: effondrement demande", "Demande -40 % à partir du jour 30.",
                     shock_start=30, shock_multiplier=0.6),
        ScenarioSpec("stress: pic de demande", f"Demande x1,6 entre les jours {a} et {b}.",
                     shock_start=a, shock_end=b, shock_multiplier=1.6),
        ScenarioSpec("stress: délais fournisseur x2", "Tous les délais de livraison doublés.",
                     lead_time_multiplier=2.0),
        ScenarioSpec("stress: rupture fournisseur", f"Aucune livraison entre les jours {a} et {b}.",
                     disruption_start=a, disruption_end=b),
        ScenarioSpec("stress: coûts d'achat +25 %", "Coût unitaire +25 %, prix inchangés.",
                     unit_cost_multiplier=1.25),
        ScenarioSpec("stress: combiné", "Demande -20 %, délais x1,5, coûts +15 %.",
                     demand_multiplier=0.8, lead_time_multiplier=1.5, unit_cost_multiplier=1.15),
    ]


def candidate_policies(include_baseline: bool = True) -> list[PolicySpec]:
    pols = []
    if include_baseline:
        # « Politique actuelle » supposée de la boutique : commander 21 jours de ventes
        # quand le stock passe sous 7 jours de ventes (hypothèse, modifiable).
        pols.append(PolicySpec("actuelle", "cover", reorder_days=7, order_days=21))
    for z in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5):
        pols.append(PolicySpec(f"sQ z={z}", "sQ", z=z))
    for z in (1.0, 2.0):
        pols.append(PolicySpec(f"sS z={z}", "sS", z=z))
    for z in (1.0, 2.0):
        pols.append(PolicySpec(f"RS R=7 z={z}", "RS", z=z, review_period=7))
    return pols
