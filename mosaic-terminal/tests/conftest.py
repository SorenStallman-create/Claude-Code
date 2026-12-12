import pytest


@pytest.fixture(autouse=True)
def _picks_feed_offline(tmp_path, monkeypatch):
    """Never touch the network or the real data dir for the picks feed in offline tests."""
    from mt.app import picks

    def _down():
        raise picks.MTError("offline (test)")

    monkeypatch.setenv("MT_DATA", str(tmp_path / "mt-data"))
    monkeypatch.setattr(picks, "_fetch_feed", _down)
