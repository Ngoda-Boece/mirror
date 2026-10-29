"""Couche « hypothèses » : tout ce que le modèle suppose, sous forme explicite et sérialisable.

Une `ExperimentConfig` est auto-suffisante : elle contient les hypothèses par produit
(y compris l'échantillon de délais observés), les politiques et les scénarios. Rejouer
une expérience = relancer `run_experiment` sur la même configuration (même graine).
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, fields


@dataclass
class ProductAssumptions:
    """Hypothèses de planification pour un produit (estimées à partir des données ou saisies)."""

    sku: str
    name: str
    price: float  # prix de vente unitaire (€)
    unit_cost: float  # coût d'achat unitaire (€)
    holding_rate_annual: float  # coût de possession annuel, en fraction du coût unitaire
    order_cost: float  # coût fixe par commande fournisseur (€)
    initial_stock: int  # stock disponible au début de l'horizon simulé
    demand_mean: float  # demande moyenne estimée (unités/jour)
    demand_mean_se: float  # erreur standard de cette estimation
    dispersion_k: float | None  # paramètre k de la binomiale négative ; None = Poisson
    weekday_factors: list[float]  # 7 coefficients (lundi=0), de moyenne 1
    lead_times: list[int]  # échantillon de délais fournisseur observés (jours, >= 1)
    source: str = "estimé à partir des données observées"

    @property
    def holding_cost_daily(self) -> float:
        return self.holding_rate_annual * self.unit_cost / 365.0

    @property
    def demand_std(self) -> float:
        """Écart-type journalier : Var = mu + mu^2 / k (binomiale négative)."""
        mu = self.demand_mean
        var = mu if self.dispersion_k is None else mu + mu * mu / self.dispersion_k
        return math.sqrt(var)

    @property
    def lead_time_mean(self) -> float:
        return sum(self.lead_times) / len(self.lead_times)

    @property
    def lead_time_std(self) -> float:
        m = self.lead_time_mean
        n = len(self.lead_times)
        if n < 2:
            return 0.0
        return math.sqrt(sum((x - m) ** 2 for x in self.lead_times) / (n - 1))


@dataclass
class PolicySpec:
    """Règle de réapprovisionnement, paramétrée à partir des hypothèses de planification.

    kind :
      - "sQ"    : point de commande s, quantité fixe Q (revue quotidienne)
      - "sS"    : min-max, on recomplète jusqu'à S quand la position <= s
      - "RS"    : revue périodique tous les R jours, recomplètement jusqu'à S
      - "cover" : règle « en jours de couverture » (s = reorder_days*mu, Q = order_days*mu)
    Les champs s / Q / S, s'ils sont renseignés, remplacent les valeurs calculées.
    """

    name: str
    kind: str
    z: float = 0.0  # facteur de sécurité
    review_period: int = 1
    q_multiplier: float = 1.0  # multiplie la quantité économique (EOQ)
    reorder_days: float = 0.0
    order_days: float = 0.0
    s: int | None = None
    Q: int | None = None
    S: int | None = None


@dataclass
class ScenarioSpec:
    """Monde simulé : écarts entre la réalité simulée et les hypothèses de planification.

    Les multiplicateurs valent 1 dans le scénario de référence. Les jours sont comptés
    à partir de 0 = premier jour de l'horizon simulé ; les fenêtres sont [début, fin).
    """

    name: str
    description: str = ""
    demand_multiplier: float = 1.0
    shock_start: int | None = None
    shock_end: int | None = None
    shock_multiplier: float = 1.0
    lead_time_multiplier: float = 1.0
    lead_time_shift: int = 0
    disruption_start: int | None = None  # aucune livraison possible dans la fenêtre
    disruption_end: int | None = None
    unit_cost_multiplier: float = 1.0
    price_multiplier: float = 1.0
    holding_multiplier: float = 1.0
    order_cost_multiplier: float = 1.0
    dispersion_multiplier: float = 1.0  # > 1 : demande plus volatile (k divisé)
    parameter_uncertainty: bool = True  # tire la demande moyenne dans N(mu, se)
    deterministic: bool = False  # validation : demande = round(mu_t), sans aléa
    fixed_lead_time: int | None = None  # validation : délai constant


@dataclass
class ExperimentConfig:
    name: str
    seed: int
    n_scenarios: int
    horizon_days: int
    start_weekday: int
    products: list[ProductAssumptions]
    policies: list[PolicySpec]
    scenarios: list[ScenarioSpec]
    fill_rate_target: float = 0.95
    stockout_penalty: float = 0.0  # pénalité par unité de demande perdue (€), 0 par défaut
    baseline_policy: str = "actuelle"

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)

    def hash(self) -> str:
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()[:16]

    @classmethod
    def from_dict(cls, d: dict) -> "ExperimentConfig":
        d = dict(d)
        d["products"] = [ProductAssumptions(**p) for p in d["products"]]
        d["policies"] = [PolicySpec(**p) for p in d["policies"]]
        d["scenarios"] = [ScenarioSpec(**s) for s in d["scenarios"]]
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})

    @classmethod
    def from_json(cls, s: str) -> "ExperimentConfig":
        return cls.from_dict(json.loads(s))

    def policy(self, name: str) -> PolicySpec:
        return next(p for p in self.policies if p.name == name)

    def scenario(self, name: str) -> ScenarioSpec:
        return next(s for s in self.scenarios if s.name == name)


@dataclass
class ResolvedPolicy:
    """Paramètres numériques effectifs d'une politique pour un produit."""

    kind: str  # "sQ", "sS" ou "RS"
    s: int = 0
    Q: int = 1
    S: int = 0
    R: int = 1
    notes: dict = field(default_factory=dict)


def resolve_policy(spec: PolicySpec, p: ProductAssumptions) -> ResolvedPolicy:
    """Calcule s, Q, S à partir des hypothèses de planification (voir MODEL.md §3).

    Période de protection P = L + R - 1 (commande en fin de jour t, réception au début
    du jour t+L, prochaine revue en fin de jour t+R).
    Stock de sécurité SS = z * sqrt(P * sigma_d^2 + mu^2 * sigma_L^2).
    EOQ = sqrt(2 K mu / h) avec h le coût de possession journalier.
    """
    mu = p.demand_mean
    R = max(1, int(spec.review_period)) if spec.kind == "RS" else 1
    P = p.lead_time_mean + R - 1
    ss = spec.z * math.sqrt(P * p.demand_std**2 + mu**2 * p.lead_time_std**2)
    h = p.holding_cost_daily
    eoq = math.sqrt(2 * p.order_cost * mu / h) if h > 0 and mu > 0 else max(mu, 1.0)

    if spec.kind == "cover":
        base, s, Q = "sQ", round(spec.reorder_days * mu), round(spec.order_days * mu)
        S = s + Q
    elif spec.kind in ("sQ", "sS"):
        base = spec.kind
        s = round(mu * P + ss)
        Q = round(spec.q_multiplier * eoq)
        S = s + Q
    elif spec.kind == "RS":
        base, s, Q = "RS", 0, 1
        S = round(mu * P + ss)
    else:
        raise ValueError(f"type de politique inconnu : {spec.kind}")

    s = spec.s if spec.s is not None else s
    Q = spec.Q if spec.Q is not None else Q
    S = spec.S if spec.S is not None else S
    return ResolvedPolicy(
        kind=base,
        s=int(s),
        Q=max(1, int(Q)),
        S=max(int(S), int(s) + 1) if base == "sS" else int(S),
        R=R,
        notes={"P": P, "safety_stock": ss, "eoq": eoq},
    )
