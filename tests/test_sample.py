"""Offline smoke test: python -m pytest tests  (or python tests/test_sample.py)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner.scan import run  # noqa: E402


def test_sample_scan():
    out = run(sample=True)
    stocks = out["stocks"]
    assert out["market"]["status"] in ("Confirmed uptrend", "Uptrend under pressure", "Correction")
    assert len(out["sectors"]) == 11
    assert any(s["grade"] == "A+" for s in stocks), "sample data should produce at least one A+"
    assert any(s["setup"]["type"] == "breakout" for s in stocks)
    assert any(s["setup"]["type"] == "pullback" for s in stocks)
    for s in stocks:
        assert len(s["checklist"]) == 7
        st = s["setup"]
        if st.get("entry"):
            assert st["stop"] < st["entry"]
            assert st["risk_pct"] <= 8.0 + 1e-9


if __name__ == "__main__":
    test_sample_scan()
    print("ok")
