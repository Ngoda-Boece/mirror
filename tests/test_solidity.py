"""Non-régression : données ou réglages qui faussaient les résultats sans alerte."""
import numpy as np
import pytest

from mirror import __main__ as cli
from mirror import data
from mirror.scenarios import _poisson_from_uniform


@pytest.fixture
def demo():
    return data.generate_demo_dataset()[0]


def test_demand_beyond_model_range_is_refused():
    # Avant : 10 000 unités par jour, sans avertissement.
    with pytest.raises(ValueError, match="hors du domaine"):
        _poisson_from_uniform(np.array([800.0]), np.array([0.5]))
    assert abs(_poisson_from_uniform(np.full(500, 690.0), np.linspace(0.001, 0.999, 500)).mean() - 690) < 3


@pytest.mark.parametrize("column,value", [("units_sold", None), ("stock_end", None), ("units_sold", "douze")])
def test_unreadable_sales_are_refused(demo, column, value):
    demo["sales"][column] = demo["sales"][column].astype(object)
    demo["sales"].loc[3, column] = value
    assert any(column in e for e in data.validate_dataset(demo))


def test_unreadable_dates_and_unsold_product_are_refused(demo):
    demo["purchase_orders"].loc[0, "receipt_date"] = "bientôt"
    assert any("dates illisibles" in e for e in data.validate_dataset(demo))
    demo = data.generate_demo_dataset()[0]
    demo["sales"] = demo["sales"][demo["sales"]["sku"] != "MUG-CERAM"]
    assert any("MUG-CERAM" in e for e in data.validate_dataset(demo))


def test_missing_days_are_reported(demo):
    assert data.dataset_warnings(demo) == []
    s = demo["sales"]
    demo["sales"] = s.drop(s[s["sku"] == "MUG-CERAM"].index[10:15])
    assert data.validate_dataset(demo) == []
    (warning,) = data.dataset_warnings(demo)
    assert "5 jour(s)" in warning and "MUG-CERAM" in warning


def test_run_does_not_overwrite_the_published_example(demo, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    data.save_dataset_csv(demo, tmp_path / "csv")
    args = ["--db", str(tmp_path / "m.db"), "run", "--data", str(tmp_path / "csv"), "--n", "3", "--n-sens", "2"]
    seen = {}
    monkeypatch.setattr(cli, "full_analysis", lambda *a, **k: seen.update(k) or False)
    assert cli.main(args) == 1  # un contrôle en échec se voit dans le code de sortie
    assert seen["out_dir"] == str(tmp_path / "resultats")


def test_missing_file_is_a_clear_refusal(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "m.db"), "run", "--data", str(tmp_path)]) == 1
    assert "products.csv" in capsys.readouterr().out
