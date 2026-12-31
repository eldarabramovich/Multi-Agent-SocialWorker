"""טסטים לא קוראים את מסד הנתונים האמיתי: load_artist מחפש בו צ'אטים מחוברים, והתוצאה הייתה תלויה במחשב."""
import pytest

from core import logger
from core.artists import load_artist


@pytest.fixture(autouse=True)
def no_real_db(tmp_path, monkeypatch):
    monkeypatch.setattr(logger, "DB_PATH", str(tmp_path / "no-real-db.db"))
    load_artist.cache_clear()
    yield
    load_artist.cache_clear()
