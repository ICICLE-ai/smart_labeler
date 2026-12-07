"""
A whole ProtoRCD run in local mode, with stub job environments: create a pipeline,
run the proposal and embedding jobs on this computer, triage the results in the
in-process triage service, export and review. Along the way, no connection may
leave the machine.
"""

import json
import os
import socket
import sys
import time

import pytest
from PIL import Image

import local.netguard as netguard
from local.jobs import dispatch


@pytest.fixture(scope="module")
def connections():
    """Every outbound connection attempt (host, port) made while the module runs."""
    seen = []

    def hook(event, args):
        if event == "socket.connect":
            sock, address = args
            if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
                seen.append(address[:2])

    sys.addaudithook(hook)
    return seen


@pytest.fixture(scope="module")
def images(home):
    folder = home / "camera"
    (folder / "day1").mkdir(parents=True)
    for i in range(6):
        Image.new("RGB", (80, 80), (i * 40, 80, 120)).save(folder / "day1" / f"img_{i}.jpg")
    return os.path.realpath(folder)


def _wait(client, auth, job_id, until=("FINISHED", "FAILED", "CANCELLED"), timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        dispatch.tick("local")
        status = client.get(f"/api/get_job_status/{job_id}", headers=auth).get_json()
        if status["status"] in until:
            return status
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} still {status['status']}")


def test_full_pipeline(client, auth, home, images, connections):
    out = os.path.realpath(home) + "/runs/out1"
    pid = client.post("/api/pipe/create", json={"name": "camera traps", "type": "PROTORCD", "description": ""},
                      headers=auth).get_json()["id"]

    # Stage 1: proposals. Prompts may have spaces locally (Tapis jobs could not).
    r = client.post(f"/api/protorcd/{pid}/detect-job", headers=auth, json={
        "system": "local", "run_on": "local", "imageDir": images, "outputDir": out,
        "text_prompt": ["red deer", "fox"], "device": "cpu"})
    assert r.status_code == 200, r.get_json()
    detect_id = r.get_json()["uuid"]
    assert detect_id.startswith("L-")

    # Stage 2 is queued behind stage 1, which writes the proposals file it reads.
    r = client.post(f"/api/protorcd/{pid}/embed-job", headers=auth, json={
        "system": "local", "run_on": "local", "imageDir": images, "cocoPath": f"{out}/proposals.coco.json",
        "outputDir": out, "models": ["dinov3", "bioclip"], "device": "auto"})
    assert r.status_code == 200, r.get_json()
    embed_id = r.get_json()["uuid"]
    assert dispatch.get(embed_id)["extra"]["after"] == detect_id

    assert _wait(client, auth, detect_id)["status"] == "FINISHED"
    assert _wait(client, auth, embed_id)["status"] == "FINISHED"
    log = client.get(f"/api/download_job_logs/{detect_id}", headers=auth).get_data(as_text=True)
    assert "wrote 160 proposals" in log and "device cpu" in log
    tail = client.get(f"/api/download_job_logs/{detect_id}?tail=1", headers=auth)
    assert tail.status_code == 200 and len(tail.get_data(as_text=True).splitlines()) <= 1

    view = client.get(f"/api/protorcd/{pid}", headers=auth).get_json()
    assert view["detect_job_id"] == detect_id and view["embed_jobs"][0]["job_id"] == embed_id

    # Triage on this computer.
    from local import triage_runner
    triage_runner.start()
    r = client.get(f"/api/protorcd/{pid}/triage/inputs", headers=auth).get_json()
    assert r["ready"], r
    r = client.post(f"/api/protorcd/{pid}/triage/session", headers=auth,
                    json={"labels": ["deer", "fox", "heron"], "batch_size": 20, "calibration_size": 20})
    assert r.status_code == 201, r.get_json()
    session = r.get_json()
    assert session["websocket_url"].startswith("ws://127.0.0.1:")

    r = client.get(f"/api/protorcd/{pid}/triage/export?save=true", headers=auth)
    assert r.status_code == 200, r.get_json()
    saved = r.get_json()["saved_path"]
    assert saved.startswith(out) and os.path.isfile(saved)

    r = client.post(f"/api/protorcd/{pid}/review", headers=auth, json={})
    assert r.status_code == 201, r.get_json()
    review = r.get_json()
    assert os.path.isfile(review["path"]) and review["system"] == "local"
    coco = json.loads(client.get(f"/api/get_file/{pid}/local?filePath={review['path']}",
                                 headers=auth).get_data())
    assert coco["annotations"] and coco["images"]

    # Nothing left this computer.
    outside = [(h, p) for h, p in connections if not netguard.allowed(h)]
    assert outside == [], outside
    assert netguard.blocked_attempts() == []


def test_cancel_a_running_job(client, auth, images, home, monkeypatch):
    monkeypatch.setenv("SL_STUB_SLEEP", "30")
    pid = client.post("/api/pipe/create", json={"name": "cancel me", "type": "PROTORCD", "description": ""},
                      headers=auth).get_json()["id"]
    r = client.post(f"/api/protorcd/{pid}/detect-job", headers=auth, json={
        "system": "local", "run_on": "local", "imageDir": images, "outputDir": os.path.realpath(home) + "/runs/c"})
    job_id = r.get_json()["uuid"]
    assert _wait(client, auth, job_id, until=("RUNNING",))["status"] == "RUNNING"
    pid_ = dispatch.get(job_id)["pid"]
    r = client.get(f"/api/cancel-job/{pid}/{job_id}", headers=auth)
    assert r.status_code == 200 and r.get_json()["status"] == "CANCELLED"
    import psutil
    deadline = time.time() + 15
    while psutil.pid_exists(pid_) and psutil.Process(pid_).status() != psutil.STATUS_ZOMBIE and time.time() < deadline:
        time.sleep(0.2)
    assert not psutil.pid_exists(pid_) or psutil.Process(pid_).status() == psutil.STATUS_ZOMBIE


def test_refusals_explain_themselves(client, auth, images, home):
    pid = client.post("/api/pipe/create", json={"name": "bad", "type": "PROTORCD", "description": ""},
                      headers=auth).get_json()["id"]
    r = client.post(f"/api/protorcd/{pid}/detect-job", headers=auth, json={
        "system": "local", "run_on": "local", "imageDir": "/etc", "outputDir": os.path.realpath(home) + "/o"})
    assert r.status_code == 403 and "outside the folders" in r.get_json()["description"]
    r = client.post(f"/api/protorcd/{pid}/embed-job", headers=auth, json={
        "system": "local", "run_on": "local", "imageDir": images, "cocoPath": images + "/nope.json",
        "outputDir": os.path.realpath(home) + "/o"})
    assert r.status_code == 400 and "does not exist yet" in r.get_json()["description"]
    r = client.post(f"/api/protorcd/{pid}/detect-job", headers=auth, json={
        "system": "ssh-abcd1234", "run_on": "local", "imageDir": "/x", "outputDir": "/y"})
    assert r.status_code == 400 and "on a cluster" in r.get_json()["description"]
    r = client.post(f"/api/protorcd/{pid}/detect-job", headers=auth, json={
        "system": "local", "run_on": "ssh-abcd1234", "imageDir": images, "outputDir": "/y"})
    assert r.status_code == 404 and "no SSH profile" in r.get_json()["description"]
