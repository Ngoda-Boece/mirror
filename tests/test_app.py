"""Test « headless » de l'interface Streamlit : chargement et lancement d'une petite comparaison."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_runs_comparison(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB", str(tmp_path / "app.db"))
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, at.exception
    assert len(at.tabs) == 7
    at.number_input[1].set_value(100).run()  # mondes par hypothèse (minimum)
    at.multiselect[0].set_value(["référence"]).run()
    next(b for b in at.button if b.label.startswith("Lancer (")).click().run()
    assert not at.exception, at.exception
    assert any("Règle de décision" in s.value for s in at.success)
