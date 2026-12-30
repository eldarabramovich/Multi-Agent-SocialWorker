"""הקונפיג של השרת: מה שאסור שיקרה בטעות. קורא את ה-YAML בלי Docker."""
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


class Loader(yaml.SafeLoader):
    """compose מוסיף תגית משלו: !override = להחליף רשימה, ולא להוסיף לה"""


Loader.add_constructor("!override", lambda loader, node: {"override": loader.construct_sequence(node, deep=True)})


def services(name):
    return yaml.load((ROOT / name).read_text(encoding="utf-8"), Loader)["services"]


BASE, PROD = services("docker-compose.yml"), services("docker-compose.prod.yml")


@pytest.mark.parametrize("name", list(PROD))
def test_server_data_is_a_named_volume(name):
    targets = dict(v.split(":")[:2][::-1] for v in PROD[name]["volumes"]["override"])
    assert targets["/app/data"] == "data"       # שם של volume, ולא נתיב במחשב


@pytest.mark.parametrize("name", list(PROD))
def test_server_reads_secrets_from_outside_the_repo_and_cannot_publish(name):
    assert PROD[name]["env_file"]["override"] == ["${BANDMATE_ENV:-/opt/bandmate/.env}"]
    environment = PROD[name]["environment"]
    assert environment["INSTAGRAM_ACCESS_TOKEN"] == environment["INSTAGRAM_ACCESS_TOKEN_BASON"] == ""


def test_everyone_is_on_israel_time():
    """שגיאת כתיב בשם חוזרת בשקט ל-UTC, ואז פוסט מתוזמן יוצא באיחור"""
    zones = {BASE["bot"]["environment"]["TZ"], BASE["dashboard"]["environment"]["TZ"],
             PROD["backup"]["environment"]["TZ"]}
    assert zones == {"Asia/Jerusalem"} and ZoneInfo(zones.pop())


def test_dashboard_is_only_reachable_from_the_machine_itself():
    ports = BASE["dashboard"]["ports"]
    assert ports and all(p.startswith("127.0.0.1:") for p in ports)
    assert not [name for name, s in PROD.items() if "ports" in s]
    assert "ports" not in BASE["bot"]


def test_health_checks():
    assert "core.health" in BASE["bot"]["healthcheck"]["test"]
    assert "scripts.backup" in PROD["backup"]["healthcheck"]["test"]


def test_backups_never_reach_git_or_the_image():
    for name in (".gitignore", ".dockerignore"):
        assert "backups/" in (ROOT / name).read_text(encoding="utf-8").split()


def test_no_database_is_tracked_by_git():
    """ה-DB מחזיק טיוטות והחלטות של אנשים אמיתיים, והריפו ציבורי"""
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if tracked.returncode:
        pytest.skip("not a git checkout")
    assert not [f for f in tracked.stdout.splitlines() if ".db" in Path(f).name]
