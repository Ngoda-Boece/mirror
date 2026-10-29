# Exemple d'analyse MIRROR

> **Avertissement.** Résultats simulés à partir d'hypothèses et de données fictives : ce ne sont pas des gains réels garantis. MIRROR n'exécute aucune commande ni transaction réelle.

Ce rapport a été généré automatiquement par `python -m mirror demo`. Tous les chiffres ci-dessous proviennent de cette exécution.

## 1. Données observées (fictives)

Jeu de démonstration généré (empreinte `f478066f80b3257c`) : 3 produits, 365 jours de ventes, historique des commandes fournisseur. Les ventes sont censurées par les ruptures.

| sku | jours observés | jours en rupture (exclus) | demande moyenne naïve (tous jours) | demande moyenne estimée (jours sans rupture) | erreur standard | dispersion k | délai moyen (j) | délai min-max (j) | nb délais observés |
|---|---|---|---|---|---|---|---|---|---|
| TSHIRT-BIO | 365 | 3 | 11.882 | 11.912 | 0.294 | 8.17 | 5.76 | 4-7 | 17 |
| MUG-CERAM | 365 | 0 | 7.047 | 7.047 | 0.227 | 4.94 | 3.88 | 3-5 | 17 |
| SAC-TOILE | 365 | 24 | 3.879 | 4.021 | 0.173 | 2.77 | 8.19 | 6-12 | 16 |

Paramètres réels ayant servi à générer les données (inconnus du modèle, affichés pour contrôle) :

| sku | vraie demande moyenne | vrai k | vrai délai moyen |
|---|---|---|---|
| TSHIRT-BIO | 12 | 8 | 5.4 |
| MUG-CERAM | 7 | 5 | 3.8 |
| SAC-TOILE | 4 | 3 | 8.4 |

## 2. Politiques comparées (paramètres calculés à partir des hypothèses)

| politique | type | s | Q | S | R | stock de sécurité | période de protection P (j) |
|---|---|---|---|---|---|---|---|
| actuelle | sQ | 83 | 250 | — | 1 | 0 | 5.76 |
| sQ z=0.0 | sQ | 69 | 393 | — | 1 | 0 | 5.76 |
| sQ z=0.5 | sQ | 78 | 393 | — | 1 | 9.2 | 5.76 |
| sQ z=1.0 | sQ | 87 | 393 | — | 1 | 18.4 | 5.76 |
| sQ z=1.5 | sQ | 96 | 393 | — | 1 | 27.6 | 5.76 |
| sQ z=2.0 | sQ | 105 | 393 | — | 1 | 36.8 | 5.76 |
| sQ z=2.5 | sQ | 115 | 393 | — | 1 | 46 | 5.76 |
| sS z=1.0 | sS | 87 | — | 480 | 1 | 18.4 | 5.76 |
| sS z=2.0 | sS | 105 | — | 498 | 1 | 36.8 | 5.76 |
| RS R=7 z=1.0 | RS | 0 | — | 163 | 7 | 22.7 | 11.76 |
| RS R=7 z=2.0 | RS | 0 | — | 185 | 7 | 45.3 | 11.76 |

(paramètres affichés pour `TSHIRT-BIO` ; voir l'interface pour les autres produits)

## 3. Comparaison — scénario de référence

Expérience n°4 : graine `42`, 1000 mondes simulés par hypothèse de demande × 4 hypothèses × 11 politiques = 44000 simulations de 90 jours (56 s). Empreinte de configuration `cb5b7bf4d2031340`.

| politique | profit moyen (€) | IC95 moyenne | P5 / P95 (€) | CVaR 5 % (€) | taux de service | écart vs actuelle (€) [IC95] | P(meilleure que actuelle) |
|---|---|---|---|---|---|---|---|
| sQ z=2.0 | 27 390 | [27 321 ; 27 459] | 25 618 / 29 229 | 25 192 | 99.97% | 514 [497 ; 530] | 100% |
| sS z=2.0 | 27 388 | [27 319 ; 27 457] | 25 616 / 29 210 | 25 190 | 99.97% | 512 [495 ; 528] | 100% |
| sQ z=1.5 | 27 384 | [27 316 ; 27 453] | 25 626 / 29 221 | 25 199 | 99.91% | 508 [492 ; 524] | 100% |
| sQ z=2.5 | 27 382 | [27 313 ; 27 451] | 25 610 / 29 205 | 25 180 | 99.99% | 506 [489 ; 522] | 100% |
| sQ z=1.0 | 27 351 | [27 283 ; 27 419] | 25 602 / 29 155 | 25 179 | 99.75% | 475 [459 ; 491] | 99% |
| sS z=1.0 | 27 350 | [27 283 ; 27 418] | 25 602 / 29 141 | 25 180 | 99.75% | 474 [458 ; 490] | 99% |
| sQ z=0.5 | 27 263 | [27 196 ; 27 329] | 25 523 / 29 045 | 25 137 | 99.41% | 387 [370 ; 403] | 94% |
| sQ z=0.0 | 27 095 | [27 030 ; 27 161] | 25 415 / 28 829 | 25 048 | 98.79% | 219 [200 ; 238] | 79% |
| actuelle | 26 876 | [26 813 ; 26 940] | 25 184 / 28 625 | 24 817 | 98.67% | 0 [0 ; 0] | 0% |
| RS R=7 z=2.0 | 26 079 | [26 014 ; 26 145] | 24 387 / 27 820 | 23 948 | 99.54% | -797 [-813 ; -781] | 1% |
| RS R=7 z=1.0 | 25 623 | [25 568 ; 25 678] | 24 198 / 27 028 | 23 768 | 97.62% | -1 253 [-1 276 ; -1 230] | 0% |

Lecture : l'IC95 porte sur la *moyenne simulée* (erreur Monte-Carlo) ; P5/P95 décrivent la dispersion des résultats d'un monde à l'autre ; l'écart vs actuelle est apparié (mêmes mondes).

### Décision recommandée par la règle

- Politique retenue : **sQ z=2.0** (profit moyen simulé maximal parmi les politiques atteignant la cible de service, cible de service 95%).
- Profit simulé moyen : 27 390 € sur 90 jours, taux de service moyen 99.97%.

- Écart apparié avec la politique actuelle : 514 € (IC95 [497 ; 530]), meilleure dans 100% des mondes ; amélioration statistiquement nette dans le modèle.


Cet écart est une propriété du modèle sous ses hypothèses, pas un gain réel attendu.

### Selon l'hypothèse de demande

| hypothèse | actuelle | sQ z=2.0 |
|---|---|---|
| référence | 26 876 | 27 390 |
| croissance +20 % | 31 715 | 32 850 |
| baisse -20 % | 21 664 | 21 842 |
| volatilité x2 | 26 780 | 27 388 |

## 4. Stress tests (scénarios défavorables)

Expérience n°5 : la recommandation, la politique actuelle et les meilleures alternatives sont rejouées dans des mondes défavorables (politiques non recalculées : elles ignorent le choc).

| scénario | politique | profit moyen (€) | CVaR 5 % (€) | service | regret (€) |
|---|---|---|---|---|---|
| référence (rappel) | actuelle | 26 876 | 24 817 | 98.7% | 514 |
| référence (rappel) | sQ z=2.0 | 27 390 | 25 192 | 100.0% | 0 |
| référence (rappel) | sS z=2.0 | 27 388 | 25 190 | 100.0% | 2 |
| référence (rappel) | sQ z=1.5 | 27 384 | 25 199 | 99.9% | 5 |
| stress: effondrement demande | actuelle | 19 815 | 18 145 | 99.4% | 169 |
| stress: effondrement demande | sQ z=2.0 | 19 982 | 18 230 | 100.0% | 2 |
| stress: effondrement demande | sS z=2.0 | 19 980 | 18 228 | 100.0% | 4 |
| stress: effondrement demande | sQ z=1.5 | 19 984 | 18 239 | 99.9% | 0 |
| stress: pic de demande | actuelle | 30 021 | 27 771 | 96.7% | 1 129 |
| stress: pic de demande | sQ z=2.0 | 31 136 | 28 777 | 99.6% | 14 |
| stress: pic de demande | sS z=2.0 | 31 149 | 28 776 | 99.7% | 0 |
| stress: pic de demande | sQ z=1.5 | 31 080 | 28 735 | 99.4% | 70 |
| stress: délais fournisseur x2 | actuelle | 23 216 | 21 487 | 86.0% | 2 641 |
| stress: délais fournisseur x2 | sQ z=2.0 | 25 820 | 24 065 | 94.6% | 38 |
| stress: délais fournisseur x2 | sS z=2.0 | 25 857 | 24 037 | 94.7% | 0 |
| stress: délais fournisseur x2 | sQ z=1.5 | 25 475 | 23 694 | 93.4% | 382 |
| stress: rupture fournisseur | actuelle | 24 573 | 21 056 | 90.3% | 2 077 |
| stress: rupture fournisseur | sQ z=2.0 | 26 650 | 22 478 | 97.3% | 0 |
| stress: rupture fournisseur | sS z=2.0 | 26 647 | 22 469 | 97.3% | 3 |
| stress: rupture fournisseur | sQ z=1.5 | 26 194 | 21 980 | 95.8% | 456 |
| stress: coûts d'achat +25 % | actuelle | 23 249 | 21 469 | 98.7% | 469 |
| stress: coûts d'achat +25 % | sQ z=2.0 | 23 718 | 21 812 | 100.0% | 0 |
| stress: coûts d'achat +25 % | sS z=2.0 | 23 716 | 21 811 | 100.0% | 2 |
| stress: coûts d'achat +25 % | sQ z=1.5 | 23 715 | 21 821 | 99.9% | 3 |
| stress: combiné | actuelle | 19 451 | 17 977 | 97.3% | 611 |
| stress: combiné | sQ z=2.0 | 20 061 | 18 391 | 99.8% | 1 |
| stress: combiné | sS z=2.0 | 20 062 | 18 389 | 99.8% | 0 |
| stress: combiné | sQ z=1.5 | 20 022 | 18 389 | 99.5% | 41 |

Regret maximal de **sQ z=2.0** : 38 € (scénario « stress: délais fournisseur x2 »).

## 5. Analyse de sensibilité (un facteur à la fois)

Expérience n°6. Chaque paramètre *réel* est déplacé alors que les politiques restent calculées sur les estimations : on mesure l'effet d'une erreur d'hypothèse.

| paramètre | multiplicateur | profit recommandée (€) | variation vs nominal (€) | écart vs actuelle (€) [IC95] | P(meilleure) |
|---|---|---|---|---|---|
| demande moyenne | 0.8 | 21 737 | -5 535 | 173 [159 ; 187] | 100% |
| demande moyenne | 1.2 | 32 723 | 5 451 | 1 138 [1 085 ; 1 191] | 100% |
| volatilité de la demande | 0.5 | 27 285 | 13 | 459 [435 ; 484] | 100% |
| volatilité de la demande | 2 | 27 244 | -28 | 591 [553 ; 628] | 100% |
| délais fournisseur | 0.7 | 27 260 | -12 | 216 [204 ; 227] | 100% |
| délais fournisseur | 1.5 | 26 933 | -339 | 1 756 [1 693 ; 1 819] | 100% |
| coût d'achat | 0.9 | 28 734 | 1 463 | 528 [499 ; 557] | 100% |
| coût d'achat | 1.2 | 24 347 | -2 925 | 475 [450 ; 500] | 100% |
| prix de vente | 0.9 | 23 030 | -4 241 | 456 [433 ; 480] | 100% |
| prix de vente | 1.1 | 31 513 | 4 241 | 565 [533 ; 597] | 100% |
| coût de possession | 0.5 | 27 402 | 130 | 580 [553 ; 608] | 100% |
| coût de possession | 2 | 27 012 | -260 | 371 [343 ; 399] | 99% |
| coût de commande | 0.5 | 27 400 | 128 | 368 [340 ; 396] | 99% |
| coût de commande | 2 | 27 016 | -256 | 795 [768 ; 823] | 100% |

## 6. Validation du modèle

| contrôle | attendu | obtenu | tolérance | résultat |
|---|---|---|---|---|
| stock nul — ventes | 0 | 0 | 0 | OK |
| stock nul — taux de service | 0 | 0 | 0 | OK |
| stock nul — profit | 0 | 0 | 1e-09 | OK |
| stock infini — taux de service | 1 | 1 | 0 | OK |
| stock infini — chiffre d'affaires | 10000 | 10000 | 1e-06 | OK |
| stock infini — coût de possession | 1798 | 1798 | 1e-06 | OK |
| s = d·L — ventes perdues | 0 | 0 | 0 | OK |
| s = d·L — nb de commandes | 20 | 20 | 0 | OK |
| s = d·(L-2) — ventes perdues | 160 | 160 | 0 | OK |
| stock de base — taux de service analytique | 0.946908 | 0.946693 | 0.003651 | OK |
| demande — moyenne | 8 | 7.9564 | 0.0653 | OK |
| demande — variance | 24 | 23.6461 | 1.2 | OK |
| moteur SimPy = référence | 0 | 9.094947017729282e-12 | 1e-06 | OK |
| conservation des stocks et de la demande | 0 | 0 | 0 | OK |
| service croissant avec z | 0 | 0 | 0 | OK |
| même graine => même résultat | 0 | 0 | 0 | OK |
| graine différente => résultat différent | 1 | 1 | 0 | OK |

17/17 contrôles réussis.

## 7. Reproduction

L'expérience n°6 a été rejouée à partir de sa seule configuration enregistrée : empreinte stockée `d4a9df2ba7c8ae7c`, empreinte recalculée `d4a9df2ba7c8ae7c` → identique.

## Limites

- Données fictives ; modèle simplifié (ventes perdues, pas de commandes en attente, pas de promotions, pas de contraintes de trésorerie ni de capacité, produits indépendants).
- L'incertitude affichée est celle du modèle (aléa + incertitude d'estimation de la demande moyenne) ; l'erreur de spécification du modèle n'est pas quantifiée.
- Le stock restant en fin d'horizon est valorisé au coût d'achat (pas de dépréciation).
