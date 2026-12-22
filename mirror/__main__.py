"""Ligne de commande MIRROR.

  python -m mirror demo [--n 1000] [--seed 42]   analyse complète sur le jeu fictif + rapport
  python -m mirror run --data DOSSIER            comparaison sur des CSV importés
  python -m mirror validate                      contrôles sur cas à résultat connu
  python -m mirror list                          expériences enregistrées
  python -m mirror reproduce ID                  rejoue une expérience et compare l'empreinte
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from . import DISCLAIMER, analysis, data, pipeline, validation
from .experiment import policy_table
from .report import build_report
from .storage import Store

ROOT = Path(__file__).resolve().parent.parent


def _progress(label):
    def f(x):
        print(f"\r  {label} : {x:5.0%}", end="", flush=True)
        if x >= 1:
            print()
    return f


def _start_weekday(ds) -> int:
    return (pd.to_datetime(ds["sales"]["date"]).max() + pd.Timedelta(days=1)).weekday()


def full_analysis(ds, ds_hash, store, *, n, seed, horizon, n_sens, truth=None, out_dir=None):
    products, est = data.estimate_assumptions(ds)
    cfg = pipeline.default_config(products, _start_weekday(ds), seed=seed, n_scenarios=n, horizon_days=horizon)
    print(f"1/4 Comparaison : {len(cfg.policies)} politiques x {len(cfg.scenarios)} hypothèses x {n} mondes")
    main = pipeline.run_and_store(cfg, "comparaison", store, ds_hash, _progress("simulation"))
    rec = main.recommendation
    print(f"    -> recommandée : {rec['policy']} ({main.duration_s:.0f} s, expérience n°{main.experiment_id})")

    ref = cfg.scenarios[0].name
    pols = [cfg.baseline_policy, rec["policy"]] + pipeline.top_policies(main.summary, ref, cfg.fill_rate_target)
    scfg = pipeline.stress_config(cfg, pols)
    print(f"2/4 Stress tests : {len(scfg.policies)} politiques x {len(scfg.scenarios)} scénarios x {scfg.n_scenarios} mondes")
    stress = pipeline.run_and_store(scfg, "stress", store, ds_hash, _progress("simulation"))
    st = analysis.robustness(stress.summary, [p.name for p in scfg.policies])

    print(f"3/4 Sensibilité : {len(analysis.SENSITIVITY_PARAMS) * 2 + 1} niveaux x {n_sens} mondes")
    sens_cfg, sens_df, sens_tab = analysis.run_sensitivity(cfg, cfg.baseline_policy, rec["policy"], n_sens)
    from .experiment import results_hash
    sens_id = store.save_experiment(sens_cfg, "sensibilité", sens_df, results_hash(sens_df), ds_hash)

    print("4/4 Validation et reproduction")
    checks = validation.run_all()
    repro = pipeline.reproduce(store, sens_id)  # la plus petite expérience : rejouée intégralement
    report = build_report(dataset_hash=ds_hash, estimation=est, truth=truth, policy_tab=policy_table(cfg),
                          main=main, stress_summary=st, stress_ids=stress.experiment_id, sens_table=sens_tab,
                          sens_id=sens_id, validation=checks, repro=repro)
    if out_dir:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "example_analysis.md").write_text(report, encoding="utf-8")
        main.summary.to_csv(out_dir / "summary_comparison.csv", index=False)
        main.paired.to_csv(out_dir / "paired_vs_baseline.csv", index=False)
        st.to_csv(out_dir / "summary_stress.csv", index=False)
        sens_tab.to_csv(out_dir / "sensitivity.csv", index=False)
        print(f"Rapport écrit : {out_dir / 'example_analysis.md'}")
    print(f"Validation : {sum(c['réussi'] for c in checks)}/{len(checks)} ; reproduction identique : {repro['identical']}")
    ok = repro["identical"] and all(c["réussi"] for c in checks)
    if not ok:
        print("ATTENTION : contrôle ou reproduction en échec, ces résultats ne sont pas fiables.", file=sys.stderr)
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mirror", description="MIRROR — " + DISCLAIMER)
    ap.add_argument("--db", default=str(ROOT / "mirror.db"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("demo", "run"):
        p = sub.add_parser(name)
        p.add_argument("--n", type=int, default=1000, help="mondes simulés par scénario (défaut 1000)")
        p.add_argument("--seed", type=int, default=42)
        p.add_argument("--horizon", type=int, default=90)
        p.add_argument("--n-sens", type=int, default=300)
        # « run » n'écrit pas dans examples/ : ce dossier contient l'analyse de référence publiée.
        p.add_argument("--out", default=str(ROOT / ("examples" if name == "demo" else "resultats")))
        if name == "run":
            p.add_argument("--data", required=True, help="dossier contenant les 3 CSV")
    sub.add_parser("validate")
    sub.add_parser("list")
    p = sub.add_parser("reproduce")
    p.add_argument("id", type=int)
    a = ap.parse_args(argv)
    if a.cmd in ("demo", "run") and (min(a.n, a.n_sens) < 2 or a.horizon < 1):
        ap.error("--n et --n-sens doivent valoir au moins 2, --horizon au moins 1")
    store = Store(a.db)

    if a.cmd == "validate":
        checks = validation.run_all()
        for c in checks:
            print(f"[{'OK' if c['réussi'] else 'ÉCHEC'}] {c['contrôle']} : attendu {c['attendu']}, "
                  f"obtenu {c['obtenu']} (tol. {c['tolérance']})")
        ok = all(c["réussi"] for c in checks)
        print(f"{sum(c['réussi'] for c in checks)}/{len(checks)} contrôles réussis")
        return 0 if ok else 1
    if a.cmd == "list":
        print(store.list_experiments().to_string(index=False))
        return 0
    if a.cmd == "reproduce":
        r = pipeline.reproduce(store, a.id)
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0 if r["identical"] else 1

    if a.cmd == "demo":
        ds, truth = data.generate_demo_dataset()
        data.save_dataset_csv(ds, ROOT / "data" / "demo")
        source = "démo fictive (générée)"
    else:
        try:
            ds, truth = data.load_dataset_csv(a.data), None
        except (OSError, ValueError) as exc:  # fichier absent, vide, mal encodé ou mal formé
            print(f"Données refusées : {exc}")
            return 1
        source = f"import CSV {a.data}"
    errors = data.validate_dataset(ds)
    if errors:
        print("Données refusées :\n- " + "\n- ".join(errors))
        return 1
    ds_hash = data.dataset_hash(ds)
    store.save_dataset(ds, ds_hash, source)
    print(DISCLAIMER)
    for w in data.dataset_warnings(ds):
        print(f"ATTENTION : {w}", file=sys.stderr)
    ok = full_analysis(ds, ds_hash, store, n=a.n, seed=a.seed, horizon=a.horizon, n_sens=a.n_sens,
                       truth=truth, out_dir=a.out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
