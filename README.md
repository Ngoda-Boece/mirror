# MIRROR — laboratoire de simulation commerciale (V1)

MIRROR construit un **double numérique simplifié** d'une petite boutique en ligne (ventes, stocks,
coûts, délais fournisseur) et l'utilise pour comparer des **politiques de réapprovisionnement** sous
plusieurs **hypothèses de demande**, puis les éprouver dans des **scénarios défavorables**.

> ⚠️ **Les résultats sont simulés à partir d'hypothèses et de données fictives. Ce ne sont pas des gains
> réels garantis.** MIRROR fonctionne en local, n'exécute aucune commande, aucune transaction et ne se
> connecte à aucun compte réel.

## Installation (Windows, Python 3.11+)

```powershell
cd C:\Users\HP\projects\mirror
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.lock.txt   # versions exactes, testées avec Python 3.11
```

(Linux/macOS : `.venv/bin/python` au lieu de `.venv\Scripts\python`.)

## Lancement

```powershell
# Interface locale (http://localhost:8501)
.venv\Scripts\python -m streamlit run app.py

# Analyse complète sur le jeu fictif : comparaison (1000 mondes x 4 hypothèses x 11 politiques),
# stress tests, sensibilité, validation, reproduction -> examples\example_analysis.md
.venv\Scripts\python -m mirror demo --n 1000 --seed 42

# Même analyse sur vos propres CSV -> resultats\ (ignoré par Git ; --out pour changer)
.venv\Scripts\python -m mirror run --data chemin\vers\dossier

# Contrôles sur cas à résultat connu
.venv\Scripts\python -m mirror validate

# Journal des expériences et reproduction d'une expérience enregistrée
.venv\Scripts\python -m mirror list
.venv\Scripts\python -m mirror reproduce 3

# Tests unitaires et de cohérence
.venv\Scripts\python -m pytest -q
```

## Ce que fait la V1

| Exigence | Où |
|---|---|
| Générer / importer des données de ventes, stocks, coûts, délais | `mirror/data.py`, onglet 1 |
| Modèle explicite de l'activité | `mirror/model.py` (SimPy), équations dans [`MODEL.md`](MODEL.md) |
| ≥ 1 000 scénarios | 1 000 mondes par hypothèse par défaut (réglable) |
| Comparer politiques et hypothèses de demande | `mirror/experiment.py`, `mirror/analysis.py`, onglet 3 |
| Identifier les décisions qui améliorent les indicateurs | règle de décision explicite (MODEL.md §5) |
| Scénarios défavorables | 6 stress tests, onglet 4 |
| Interface locale | `app.py` (Streamlit) |
| Enregistrer et reproduire chaque expérience | `mirror/storage.py` (SQLite `mirror.db`), onglet 7 |
| Incertitude et sensibilité | IC95, P5/P95, CVaR 5 %, écarts appariés ; sensibilité un-facteur-à-la-fois, onglet 5 |
| Validation sur cas connus | `mirror/validation.py`, onglet 6, `tests/` |

### Séparation observé / hypothèses / simulé

- **Observé** : les trois CSV (ou le jeu fictif), stockés tels quels dans la table `datasets`.
- **Hypothèses** : `ExperimentConfig` — paramètres estimés (modifiables dans l'onglet 2), politique
  actuelle supposée, scénarios. Sérialisée en JSON avec chaque expérience.
- **Simulé** : table `results` (une ligne par scénario × politique × monde). L'interface étiquette
  chaque section.

## Format des données importées

`products.csv`

| colonne | sens |
|---|---|
| `sku`, `name` | identifiant, libellé |
| `price`, `unit_cost` | prix de vente et coût d'achat unitaires (€) |
| `holding_rate_annual` | coût de possession annuel en fraction du coût (ex. 0.25) |
| `order_cost` | coût fixe par commande fournisseur (€) |
| `initial_stock` | stock au début de l'horizon simulé |

`sales.csv` : `date` (AAAA-MM-JJ), `sku`, `units_sold`, `stock_end` (stock en fin de journée ; 0 = rupture).

`purchase_orders.csv` : `sku`, `order_date`, `receipt_date` (vide si non reçue), `qty`.

Un exemple complet est écrit dans `data/demo/` par `python -m mirror demo`.

## Dépannage

| Symptôme | Que faire |
|---|---|
| `Données refusées` | Le message nomme le fichier et la colonne. CSV en UTF-8, séparés par des virgules |
| `jour(s) sans ligne` | Ajouter les jours sans vente avec `units_sold = 0`, sinon la demande est surestimée |
| `demande journalière hors du domaine du modèle` | Le tirage est limité à 700 unités/jour/produit : simuler en lots (ex. par carton) |
| `reproduce` renvoie `identical: false` | Comparer `versions_at_save` et `versions_now`, puis réinstaller `requirements.lock.txt` |

`requirements.txt` donne les bornes acceptées, `requirements.lock.txt` les versions exactes qui reproduisent les empreintes.

## Structure

```
mirror/
  app.py                 interface Streamlit
  MODEL.md               équations, règles, critères de validation, limites
  mirror/
    config.py            hypothèses, politiques, scénarios (dataclasses sérialisables) + calcul s/Q/S
    model.py             moteur de simulation SimPy (déterministe à monde fixé)
    scenarios.py         tirage des mondes (graine, nombres aléatoires communs), catalogues
    data.py              jeu fictif, import/validation CSV, estimation des hypothèses
    experiment.py        exécution politiques x scénarios x mondes, empreinte des résultats
    analysis.py          résumés, IC, CVaR, comparaisons appariées, recommandation, sensibilité
    pipeline.py          orchestration partagée CLI / interface, reproduction
    storage.py           journal SQLite
    validation.py        cas à résultat connu + implémentation de référence indépendante
    report.py            rapport Markdown
  tests/                 tests unitaires, de cohérence, de bout en bout et de l'interface
  examples/              exemple d'analyse généré (rapport + CSV)
```

## Résultats obtenus

Voir [`examples/example_analysis.md`](examples/example_analysis.md), produit par
`python -m mirror demo --n 1000 --seed 42` ; et [la section « Résultats de validation »](#résultats-de-validation).

## Résultats de validation

Obtenus le 2026-10-22 (Windows 11, Python 3.11.9, numpy 2.4.6, pandas 2.3.3, simpy 4.1.2, streamlit 1.66.1) :

- `pytest -q` : **31 tests réussis** (≈ 60 s), dont un test headless de l'interface (AppTest Streamlit).
- `python -m mirror validate` : **17/17 contrôles** sur cas à résultat connu (formules exactes à la main,
  formule analytique du stock de base, moments de la binomiale négative, égalité exacte avec une
  implémentation de référence indépendante, conservation, monotonie, graine).
- Estimation sur le jeu fictif : demande moyenne retrouvée à ±3 % des vraies valeurs ; pour SAC-TOILE
  (24 jours de rupture), l'estimation naïve donne 3,88/j, l'estimation corrigée 4,02/j, la vraie valeur est 4,0/j.
- Reproduction : l'expérience n°1 (44 000 simulations) rejouée depuis sa seule configuration redonne
  la même empreinte de résultats (`a86ff7be310693a7`).
- Performance : ≈ 1 ms par simulation (3 produits × 90 jours) ; l'analyse `demo` complète prend ≈ 1 min 30.

Principaux résultats de l'exemple (données fictives, **valeurs simulées**) :

- Sous l'hypothèse de référence, `sQ z=2.0` (point de commande avec stock de sécurité, Q = EOQ) donne
  un profit simulé moyen de 27 390 € sur 90 jours contre 26 876 € pour la politique actuelle supposée :
  écart apparié **+514 € [IC95 +497 ; +530]**, meilleure dans 100 % des 1 000 mondes.
- `sQ z=1.5`, `sQ z=2.0`, `sQ z=2.5` et `sS z=2.0` sont **indiscernables** entre elles (écarts de quelques
  euros, IC qui se recouvrent) : la conclusion robuste est « stock de sécurité z ≥ 1,5 et lots EOQ »,
  pas le choix précis de z.
- Les politiques à revue hebdomadaire (`RS R=7`) font moins bien que la politique actuelle dans ce modèle.
- Stress tests : la politique actuelle est la plus fragile quand les délais doublent (service 86,0 % contre
  94,6 %) ou en cas de rupture fournisseur ; le regret maximal de `sQ z=2.0` est de 38 €.
- Sensibilité : la recommandation reste meilleure que la politique actuelle pour tous les paramètres testés
  (IC95 de l'écart toujours > 0) ; l'effet le plus fort sur le profit vient de la demande et du prix.

## Limites

Voir MODEL.md §7. En particulier : modèle mono-échelon par produit, ventes perdues, pas de tendance,
promotions, budget ni capacité ; l'incertitude affichée est celle du modèle, pas l'erreur du modèle
par rapport à la réalité. Une V2 devrait d'abord confronter le modèle à des données réelles hors
échantillon (backtest) avant toute utilisation pour décider.
