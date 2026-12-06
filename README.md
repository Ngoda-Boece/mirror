<p align="right"><sub><a href="./README.fr.md">Lire en français</a></sub></p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/banner-dark.svg">
  <img src="./docs/assets/banner-light.svg" alt="MIRROR: a digital twin of a small online shop that compares 11 restocking policies over 1,000 simulated worlds, with stress tests. Simulated, and labelled so." width="100%">
</picture>

<p align="center">
  <a href="https://github.com/Ngoda-Boece/mirror/actions/workflows/ci.yml"><img src="https://github.com/Ngoda-Boece/mirror/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab" alt="Python 3.11+">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="Apache-2.0"></a>
</p>

**MIRROR is a simulation lab for restocking decisions.** It builds a simplified digital twin of a small online shop (sales, stock, costs, supplier lead times), compares **restocking policies** under several **demand hypotheses**, then puts them through **adverse scenarios**. Every experiment is stored and can be replayed to the same result.

> [!WARNING]
> Results are simulated from assumptions and fictional data. They are not guaranteed real gains. MIRROR runs locally, places no order, makes no transaction and connects to no real account.

## What it tells you

On the demo dataset (fictional, **simulated values**), `python -m mirror demo --n 1000 --seed 42`:

- Under the reference hypothesis, a reorder point with safety stock and EOQ lots (`sQ z=2.0`) makes a simulated mean profit of €27,390 over 90 days, against €26,876 for the assumed current policy: a paired difference of **+€514 [95 % CI +497; +530]**, better in 100 % of the 1,000 worlds.
- `sQ z=1.5`, `sQ z=2.0`, `sQ z=2.5` and `sS z=2.0` are **indistinguishable** (a few euros apart, overlapping intervals). The robust conclusion is "safety stock with z ≥ 1.5 and EOQ lots", not a precise z. MIRROR says so instead of crowning a false winner.
- Weekly review policies (`RS R=7`) do worse than the current policy in this model.
- Stress tests: the current policy is the most fragile when lead times double (service 86.0 % vs 94.6 %) or when a supplier fails; the maximum regret of `sQ z=2.0` is €38.
- Sensitivity: the recommendation stays better than the current policy for every parameter tested (95 % CI of the difference always > 0).

<img src="docs/assets/comparison.jpg" alt="MIRROR comparison tab: experiment of 44,000 simulations in 61 s; decision rule picks sQ z=2.0 with +514 € paired difference (95% CI +497 to +530); charts of simulated profit P5 to P95 per policy and profit against service level" width="100%">

The full generated report is in [`examples/example_analysis.md`](examples/example_analysis.md).

## Quick start

Python 3.11+.

```bash
git clone https://github.com/Ngoda-Boece/mirror && cd mirror
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

python -m streamlit run app.py          # local interface on http://localhost:8501
python -m mirror demo --n 1000 --seed 42  # full analysis: 1,000 worlds x 4 hypotheses x 11 policies
python -m mirror validate               # 17 checks on cases with a known answer
python -m pytest -q                     # 31 tests, about 1 minute
```

Your own data: `python -m mirror run --data path/to/folder` with `products.csv`, `sales.csv` and `purchase_orders.csv` (formats in [README.fr.md](README.fr.md#format-des-données-importées)). Past experiments: `python -m mirror list`, `python -m mirror reproduce <id>`.

The interface and CLI messages are in French.

## How it works

```mermaid
flowchart LR
    O[Observed<br/>3 CSV files or demo data] --> E[Estimate<br/>demand, lead times,<br/>censored by stock-outs]
    E --> H[Hypotheses<br/>editable, saved as JSON]
    H --> S[Simulate<br/>SimPy, common random numbers]
    S --> A[Analyse<br/>CI95, P5/P95, CVaR 5 %,<br/>paired differences]
    A --> D[Decision rule<br/>+ stress tests + sensitivity]
    S -.-> DB[(SQLite journal<br/>replay by id)]
```

The model, its equations, the decision rule and its limits are written down in [`MODEL.md`](MODEL.md) (French). The interface keeps three things apart and labels each: what was **observed** (the CSV files, stored as they are), what is **assumed** (the configuration, saved with every experiment), and what is **simulated** (one row per scenario × policy × world).

## Evidence

- **31 tests** pass, including a headless test of the Streamlit interface. They run in CI on every push.
- **17/17 validation checks** on cases with a known answer: hand-computed formulas, the analytical base-stock formula, negative binomial moments, exact equality with an independent reference implementation, conservation, monotonicity, seed.
- **Estimation**: mean demand recovered within ±3 % of the true values on the demo data. For a product with 24 stock-out days, the naive estimate gives 3.88/day, the censoring-aware estimate 4.02/day, the truth is 4.0/day.
- **Reproducible**: experiment #1 (44,000 simulations) replayed from its configuration alone gives the same results fingerprint (`a86ff7be310693a7`).
- About 1 ms per simulation (3 products × 90 days).

## Limits

Single echelon per product, lost sales, no trend, promotions, budget or capacity. The uncertainty shown is the model's, not the model's error against reality: before using it to decide, a V2 should first be backtested on real out-of-sample data. See `MODEL.md` §7.

## FAQ

**Is this a forecasting tool?** No. It estimates simple demand parameters, then compares decision policies under several hypotheses about the future. The point is to find decisions that hold up across hypotheses, not to predict one.

**Why paired differences?** Every policy is simulated on the same random worlds (common random numbers), so the difference between two policies is measured world by world. That is why ±€16 is enough to separate a €514 gain from noise.

**Can I trust the recommendation?** Only within the model. MIRROR states that on every screen and in every report.

## License

[Apache-2.0](./LICENSE). GitHub's "Cite this repository" button uses [`CITATION.cff`](./CITATION.cff).

Built by [Ngoda Boece](https://ngoda-boece.pages.dev/en/), AI & data student in Paris.
