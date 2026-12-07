"""The Postgres queries in db.py, run on SQLite."""

import time

import db


def test_backend_is_sqlite():
    assert db.DB_BACKEND == "sqlite"


def test_sql_translation():
    assert db._sql("SELECT * FROM t WHERE a = %s") == "SELECT * FROM t WHERE a = ?"
    assert "INTEGER PRIMARY KEY AUTOINCREMENT" in db._sql("CREATE TABLE x(id SERIAL PRIMARY KEY)")
    assert "SERIAL" not in db._sql("CREATE TABLE x(\n        seq SERIAL,\n        id TEXT PRIMARY KEY)")


def test_pipeline_and_protorcd_records():
    pid = int(db.create_pipeline("someone", {"name": "p", "type": "PROTORCD"}))
    assert [p["pipelineid"] for p in db.get_pipelines("someone")] == [pid]
    db.update_protorcd(pid, {"detect_config": {"a": 1}, "detect_job_id": "L-1"})
    db.add_protorcd_embed_job(pid, "L-2", {"models": ["dinov3"]})
    db.add_protorcd_embed_job(pid, "L-3", {"models": ["bioclip"]})
    rec = db.get_protorcd(pid)
    assert rec["detect_config"] == {"a": 1}
    assert [j["job_id"] for j in rec["embed_jobs"]] == ["L-2", "L-3"]

    db.add_protorcd_script("a" * 20, pid, "detect", {}, {}, [], "b", "i")
    time.sleep(1.1)
    db.add_protorcd_script("b" * 20, pid, "detect", {}, {}, [], "b", "i")
    db.add_protorcd_script("c" * 20, pid, "embed", {}, {}, [], "b", "i")
    latest = db.latest_protorcd_scripts(pid)
    assert latest["detect"]["id"] == "b" * 20 and latest["embed"]["id"] == "c" * 20

    db.create_annotator_configuration(pid, {"system": "local", "srcImgDir": "/x"})
    cfg = db.get_all_annotator_configurations(pid)[0]
    assert cfg["srcimgdir"] == "/x"  # lower-cased keys, as Postgres returns them

    assert db.delete_pipeline(pid, "someone")
    assert db.get_pipelines("someone") == []
    assert db.get_protorcd(pid)["embed_jobs"] == []
