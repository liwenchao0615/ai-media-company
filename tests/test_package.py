"""What ships: migrations, import of the first edition, configuration, licences, no secrets and no personal data."""
import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
import yaml
from studio import config, db, legacy, metrics, money, publish, service

ROOT = config.ROOT
KINDS = (".py", ".md", ".yaml", ".yml", ".js", ".css", ".html", ".sql", ".txt", ".json", ".toml", ".cmd", ".sh", ".lock")
FOLDERS = ("", "studio", "studio/roles", "studio/migrations", "config", "web", "tests", "docs", "examples/demo", ".github/workflows")
TEXT = [p for d in FOLDERS for p in (ROOT / d).glob("*") if p.is_file() and (p.suffix in KINDS or p.name == ".env.example")]


# ------------------------------------------------------------------ migrations
def test_an_old_database_is_upgraded_with_a_backup_and_can_go_back():
    c = sqlite3.connect(db.path())
    assert db.migrate(c, upto=1) == [1]
    c.execute("INSERT INTO settings(key,value,updated_at) VALUES('auto','true','2026-12-01T00:00:00Z')")
    c.commit()
    c.close()
    assert db.setting("auto") is True  # opening it upgrades it
    assert db.val("SELECT COUNT(*) FROM pragma_table_info('topics') WHERE name='legacy_ref'") == 1
    b = list((config.data_dir() / "backups").glob("*before-v*.db"))
    assert len(b) == 1
    old = sqlite3.connect(b[0])
    assert old.execute("PRAGMA user_version").fetchone()[0] == 1 and old.execute("SELECT value FROM settings").fetchone()[0] == "true"
    old.close()


def test_a_newer_database_is_refused_not_damaged():
    c = sqlite3.connect(db.path())
    c.execute("PRAGMA user_version=99")
    c.commit()
    c.close()
    with pytest.raises(RuntimeError, match="新"):
        db.q("SELECT 1")


def test_a_restored_video_continues_from_where_the_backup_was(quick, desk_):
    pid = desk_.begin()
    assert desk_.run(pid)["wait_kind"] == "final"
    calls = db.val("SELECT COUNT(*) FROM model_calls")
    f = service.backup()
    service.decide(pid, "final", "approve")
    assert desk_.run(pid)["status"] == "done"
    service.restore(f)
    p = desk_.run(pid)  # the checkpoint file said "finished"; the restored records say "waiting for you"
    assert (p["status"], p["wait_kind"]) == ("waiting", "final") and db.val("SELECT COUNT(*) FROM distributions") == 0
    service.decide(pid, "final", "approve")
    assert desk_.run(pid)["status"] == "done" and db.val("SELECT COUNT(*) FROM distributions WHERE state='rehearsed'") == 3
    assert db.val("SELECT COUNT(*) FROM renders") == 1 and db.val("SELECT COUNT(*) FROM model_calls") == calls  # nothing was made or asked twice


def test_restoring_never_forgets_a_real_upload_or_real_money(production, live):
    p = production()
    f = service.backup()
    did = live(p, "youtube", "private")
    assert publish.submit(did)["state"] == "private"
    lost = live(p, "x", "public")
    db.update("distributions", lost, state="uploading")
    service.expense("素材", 5, "CNY", "")
    money.reserve(.2, purpose="写稿", pid=p["id"], creator_id=p["creator_id"])
    r = service.restore(f)
    assert (r["uploads"], r["payments"]) == (2, 2)
    now = {d["platform"]: d for d in db.q("SELECT * FROM distributions")}
    assert now["youtube"]["state"] == "private" and now["youtube"]["external_id"] and now["x"]["state"] == "unknown"
    for d in now.values():  # approved again after the restore, still neither can be uploaded a second time
        assert service.approve_live(p["id"], d["platform"], d["visibility"])["distribution"]["id"] == d["id"]
        assert publish.submit(d["id"])["state"] == d["state"] and db.val("SELECT attempts FROM distributions WHERE id=?", d["id"]) == d["attempts"]
    assert money.spent(cash=True) == money.micros(5) and db.val("SELECT COUNT(*) FROM reservations WHERE state='held'") == 1
    again = service.restore(f)
    assert (again["uploads"], again["payments"]) == (2, 2) and money.spent(cash=True) == money.micros(5)  # not doubled


def test_restore_works_when_the_database_is_newer_than_the_program(production):
    production()
    f = service.backup()
    with closing(sqlite3.connect(db.path())) as c:
        c.execute("PRAGMA user_version=99")
        c.commit()
    db.reopen()
    service.restore(f)
    assert db.val("SELECT COUNT(*) FROM productions") == 1
    with pytest.raises(ValueError, match="更新的版本"):
        service.restore(next((config.data_dir() / "backups").glob("*before-restore*")))


# ------------------------------------------------------------------ the first edition
@pytest.fixture
def old(tmp_path):
    d = tmp_path / "old" / "data"
    v = d / "phone-20261225"
    v.mkdir(parents=True)
    rows = [{"category": "科技", "title": f"Phone test {i}", "url": f"https://www.youtube.com/watch?v=t{i}", "source": "Chan", "platform": "YouTube", "views": 100 + i,
             "published": "2026-12-24T01:00:00+00:00", "collected": "2026-12-25T01:00:00+00:00"} for i in range(3)]
    (d / "topics.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    (d / "usage.json").write_text(json.dumps([{"uid": v.name, "role": "编剧", "input": 900, "output": 300, "time": "2026-12-25T02:00:00+00:00"}]), encoding="utf-8")
    (v / "job.json").write_text(json.dumps({"category": "科技", "title": "旧片子", "created": "2026-12-25T02:00:00+00:00", "topic": rows[0], "scenes": [{"text": "连续工作了九万小时。", "headline": "九万小时", "highlight": "九万"}]}), encoding="utf-8")
    (v / "posts.json").write_text(json.dumps({"YouTube": "a", "X": "b", "TikTok": "c"}), encoding="utf-8")
    (v / "preview-youtube.json").write_text(json.dumps({"platform": "YouTube", "mode": "preview", "submitted": False, "time": "2026-12-25T03:00:00+00:00"}), encoding="utf-8")
    (v / "video.mp4").write_bytes(b"old video")
    return tmp_path / "old"


def test_importing_the_first_edition(old):
    before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    r = legacy.run(old)
    assert r["topics"] == 3 and len(r["videos"]) == 1 and "restore" in r["undo"]
    again = legacy.run(old)
    assert (again["topics"], again["videos"]) == (0, [])
    assert {p: p.read_bytes() for p in old.rglob("*") if p.is_file()} == before  # the old folder is only read
    p = db.one("SELECT * FROM productions")
    assert p["origin"] == "legacy" and {t["status"] for t in db.q("SELECT status FROM topics")} == {"expired"} and db.val("SELECT COUNT(*) FROM ledger") == 0
    for go in (lambda: service.rehearse(p["id"]), lambda: service.approve_live(p["id"], "youtube", "private"), lambda: service.rerender(p["id"])):
        with pytest.raises(service.Refused, match="旧版"):
            go()  # it never went through the fact checks, so it cannot be published from here
    assert metrics.company()["revenue"] is None
    service.restore(r["backup"])
    assert db.val("SELECT COUNT(*) FROM productions") == 0


# ------------------------------------------------------------------ what is in the repository
def test_configuration_is_complete_and_safe_by_default():
    assert not config.live_enabled() and money.limits("technology")["day"] > 0 and not service.settings()["auto"]
    assert len(config.creators()) == 3
    for c in config.creators():
        assert c["targets"] and c["sources"] and c["timezone"] and {t["platform"] for t in c["targets"]} == {"youtube", "tiktok", "x"}


def test_the_credential_template_lists_every_setting_and_holds_none():
    t = (ROOT / ".env.example").read_text(encoding="utf-8")
    names = set(re.findall(r"^#?\s*([A-Z_]{5,})=", t, re.M))
    assert set(config.CREDENTIALS) <= names, set(config.CREDENTIALS) - names
    for line in t.splitlines():
        k, _, v = line.lstrip("# ").partition("=")
        assert k not in config.CREDENTIALS or not v.strip(), line


def test_no_secret_or_personal_path_is_shipped():
    bad = re.compile(r"sk-ant-[\w-]{10,}|AIza[\w-]{30,}|GOCSPX-[A-Za-z0-9]{20,}|ghp_\w{30,}|-----BEGIN [A-Z ]*PRIVATE KEY|C:\\+Users\\+(?!you|name|你)\w+|[\w.+-]+@(?!example\.)[\w-]+\.(?:com|cn|net|org|edu|io)\b")
    for p in TEXT:
        m = bad.search(p.read_text(encoding="utf-8"))
        assert not m or p.name == "test_package.py", (p.name, m and m[0])


def test_every_document_that_code_or_docs_point_to_exists():
    for p in TEXT:
        s = p.read_text(encoding="utf-8")
        for ref in set(re.findall(r"\b(docs/[\w-]+\.md)", s)):
            assert (ROOT / ref).exists(), (p.name, ref)
        if p.suffix == ".md":
            for ref in re.findall(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", s):
                assert (p.parent / ref).exists(), (p.name, ref)


def test_licences_are_present_and_name_every_dependency():
    n = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8").lower()
    lock = [re.match(r"[\w.-]+", x)[0].lower() for x in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines() if re.match(r"\w", x)]
    assert len(lock) > 25 and not [x for x in lock if x not in n and x.replace("-", "_") not in n]
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").strip() and "kokoro" in n and "noto" in n


def test_pip_can_read_the_requirements_on_any_windows_language():
    for f in ("requirements.txt", "requirements.lock"):
        assert (ROOT / f).read_bytes().isascii(), f


def test_the_skill_file_is_short_and_only_names_real_commands():
    s = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    head = yaml.safe_load(s.split("---")[1])
    assert re.fullmatch(r"[a-z0-9-]{1,64}", head["name"]) and 40 < len(head["description"]) <= 1024 and len(s.splitlines()) < 200
    known = subprocess.run([sys.executable, str(ROOT / "mc.py"), "--help"], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
    for p in [x for x in TEXT if x.suffix == ".md"]:
        for cmd in set(re.findall(r"mc\.py (?:--by \S+ |--json )*([a-z][a-z-]+)", p.read_text(encoding="utf-8"))):
            assert re.search(rf"\b{cmd}\b", known), (p.name, cmd)


# ------------------------------------------------------------------ the installer
@pytest.fixture
def installer():
    import importlib.util
    spec = importlib.util.spec_from_file_location("installer", ROOT / "install.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_voice_file_is_checked_before_use(installer, monkeypatch, capsys):
    for known in installer.MODEL_SHA256:
        installer.check_voice(known, False)
    monkeypatch.setattr(installer, "published_digest", lambda: "b" * 64)
    with pytest.raises(RuntimeError, match="没有通过"):
        installer.check_voice("a" * 64, True)  # not what the publisher offers either: never accepted, even with the flag
    with pytest.raises(RuntimeError, match="--accept-new-voice"):
        installer.check_voice("b" * 64, False)
    installer.check_voice("b" * 64, True)
    assert "没有和这个版本一起测试过" in capsys.readouterr().out
    monkeypatch.setattr(installer, "published_digest", lambda: None)  # offline, or the publisher gives no digest
    with pytest.raises(RuntimeError):
        installer.check_voice("b" * 64, True)
