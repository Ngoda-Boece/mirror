# Modèle MIRROR V1 — équations et règles

> Le modèle est volontairement minimal. Chaque règle ci-dessous correspond à une ligne de code
> identifiable (`mirror/model.py`, `mirror/scenarios.py`, `mirror/config.py`).

## 0. Trois couches séparées

| Couche | Contenu | Où |
|---|---|---|
| **Observé** | ventes journalières, stock de fin de journée, commandes fournisseur, prix et coûts | CSV / table `datasets` |
| **Hypothèses** | demande moyenne estimée et son erreur standard, dispersion, saisonnalité, échantillon de délais, politique actuelle supposée, scénarios | `ExperimentConfig` (JSON enregistré) |
| **Simulé** | trajectoires et indicateurs de chaque monde simulé | table `results` |

Le jeu de démonstration est **fictif** ; il est généré par le moteur lui-même avec des paramètres
« vrais » cachés, ce qui permet de vérifier que l'estimation les retrouve.

## 1. Demande

Pour le produit *i*, le jour *t* de l'horizon simulé :

- niveau de demande du monde *n* : `m_i ~ max(0,01·μ̂_i, N(μ̂_i, se_i²))` (incertitude d'estimation ;
  désactivable par scénario) ;
- moyenne journalière : `μ_it = m_i · M · f_i(jour_semaine(t)) · C(t)` où `M` est le multiplicateur
  du scénario, `f_i` les coefficients hebdomadaires (moyenne 1) et `C(t)` le choc éventuel sur une fenêtre ;
- demande : binomiale négative par mélange gamma-Poisson, `λ_it ~ Gamma(k_i, μ_it/k_i)`,
  `D_it ~ Poisson(λ_it)`, donc `E[D] = μ`, `Var[D] = μ + μ²/k` (Poisson si `k` absent). Le scénario
  « volatilité » divise `k` par un facteur.

La loi de Poisson est tirée par inversion de la fonction de répartition : une même uniforme donne une
demande croissante en λ, ce qui couple de façon monotone les scénarios « demande ±x % ».

## 2. Déroulement d'une journée (temps discret, moteur SimPy)

Livraisons aux temps entiers *t*, opérations du jour au temps *t + 0,5* :

1. début du jour *t* : réception des commandes dues (`stock += q`) ;
2. ventes : `V_t = min(stock, D_t)` ; ventes perdues `P_t = D_t − V_t` (**pas de commandes en attente**) ;
3. `stock −= V_t` ; coût de possession `h · stock` (stock de fin de journée) ;
4. revue : position `IP = stock + en_commande`, quantité selon la politique (§3) ;
5. une commande passée le jour *t* avec un délai `L` est vendable le jour `t + L` (`L ≥ 1`) ;
   si `t + L` tombe dans une fenêtre de rupture fournisseur `[a, b)`, elle arrive le jour `b`.

Délais : ré-échantillonnage de l'échantillon observé, `L = max(1, round(L_obs · m_L + décalage))`.

## 3. Politiques de réapprovisionnement

Hypothèses de planification : `μ`, `σ_d = sqrt(μ + μ²/k)`, `L̄`, `σ_L` (écart-type des délais observés),
`h = taux_annuel · coût / 365`, `K` coût par commande.

- Période de protection : `P = L̄ + R − 1` (R = 1 en revue quotidienne).
- Stock de sécurité : `SS = z · sqrt(P · σ_d² + μ² · σ_L²)`.
- Quantité économique : `EOQ = sqrt(2 K μ / h)`.

| Type | Paramètres | Règle (fin de journée) |
|---|---|---|
| `sQ` | `s = round(μP + SS)`, `Q = round(EOQ)` | si `IP ≤ s` : commander `n·Q`, plus petit `n` tel que `IP + nQ > s` |
| `sS` | `s` idem, `S = s + Q` | si `IP ≤ s` : commander `S − IP` |
| `RS` | `S = round(μP + SS)`, revue tous les `R` jours | si `t mod R = 0` : commander `max(0, S − IP)` |
| `cover` (« actuelle ») | `s = 7μ`, `Q = 21μ` | comme `sQ` — **hypothèse** sur la pratique actuelle |

Les politiques sont calculées sur les **hypothèses**, jamais sur le monde simulé : dans les scénarios
défavorables, elles ignorent le choc (comme le ferait un décideur réel).

## 4. Estimation à partir des données observées

- `μ̂` = moyenne des ventes des jours **sans rupture** (`stock_end > 0`). Les jours de rupture sont
  censurés (demande ≥ ventes) ; les inclure biaiserait `μ̂` vers le bas. L'exclusion laisse un léger biais
  résiduel (les jours exclus sont ceux de forte demande à stock faible), documenté par le test de
  récupération des paramètres.
- `se = écart-type / sqrt(n)` ; `f_i` = moyenne par jour de semaine / moyenne globale ;
- `k̂ = μ̂² / (Var − μ̂)` sur la série désaisonnalisée (Poisson si `Var ≤ μ̂`) ;
- délais : différences `date de réception − date de commande` des commandes reçues.

## 5. Indicateurs et règle de décision

Par monde simulé (somme sur les produits et l'horizon) :

- `profit = Σ (prix − coût)·V − Σ h·stock − K·nb_commandes − pénalité·Σ P` (pénalité = 0 par défaut).
  Le stock restant en fin d'horizon est valorisé au coût (il n'est ni vendu ni déprécié) ;
- taux de service (fill rate) `= Σ V / Σ D` ; jours de rupture ; valeur moyenne du stock ; nb de commandes.

Résumés par (scénario, politique) : moyenne et IC95 de la moyenne (normal, erreur Monte-Carlo),
P5/P50/P95, CVaR 5 % (moyenne des 5 % pires mondes), probabilité de service sous la cible.
Comparaison **appariée** avec la politique actuelle (mêmes mondes) : écart moyen, IC95, part des mondes
où la politique est meilleure.

**Règle de décision** : parmi les politiques dont le taux de service moyen ≥ cible, retenir le profit
moyen maximal ; l'amélioration n'est dite nette que si l'IC95 apparié de l'écart est entièrement positif.
Puis : stress tests (regret par scénario défavorable) et sensibilité « un facteur à la fois ».

## 6. Reproductibilité et validation

- Le monde *n* est tiré avec `default_rng([graine, n])` : identique pour toutes les politiques et tous
  les scénarios (nombres aléatoires communs). Le moteur est déterministe à monde fixé.
- Chaque expérience enregistre sa configuration complète (JSON), sa graine, les versions logicielles et
  une empreinte SHA-256 des résultats ; `python -m mirror reproduce ID` la rejoue et compare l'empreinte.

Cas à résultat connu (`mirror/validation.py`) :

| Contrôle | Résultat attendu |
|---|---|
| stock nul, pas de commande | ventes 0, service 0, profit 0 |
| stock infini, demande constante d | service 1, CA = p·d·T, possession = h·(T·I0 − d·T(T+1)/2) |
| demande constante, `s = d·L` | aucune vente perdue ; nombre de commandes calculé à la main |
| demande constante, `s = d·(L−2)` | d unités perdues par cycle, nombre de cycles calculé à la main |
| stock de base, `R = 1`, `L = 1`, Poisson(λ) | taux de service = `E[min(D,S)]/λ` (formule exacte) |
| moments de la demande | moyenne μ et variance μ + μ²/k |
| moteur SimPy vs boucle de référence indépendante | résultats identiques (écart < 1e-6) |
| conservation | stock initial + reçu − vendu = stock final ; demande = ventes + perdues |
| monotonie | le service moyen ne diminue pas quand z augmente |
| graine | même graine ⇒ même résultat ; autre graine ⇒ résultat différent |

## 7. Limites connues de la V1

Produits indépendants (pas de substitution ni de budget commun), ventes perdues sans report, pas de
promotions ni de tendance estimée (couvertes par les hypothèses ±20 %), pas de contrainte de trésorerie,
de capacité de stockage ou de minimum de commande, commandes en cours à la date de départ supposées déjà
reçues. L'incertitude affichée ne couvre pas l'erreur de spécification du modèle.
