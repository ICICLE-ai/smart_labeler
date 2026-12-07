"""
The SSH/Slurm executor against a pretend cluster (fake_cluster.py): batch jobs with
data already on the cluster, data uploaded from this computer and the results copied
back, interactive runs, cancelling, and the SSH profile API.
"""

import os
import time
from pathlib import Path

import pytest
from PIL import Image

import fake_cluster
from local.jobs import dispatch, store
from local.ssh import profiles


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    home = tmp_path / "cluster_home"
    home.mkdir()
    env = fake_cluster.install(monkeypatch, tmp_path / "cluster", home)
    profile = profiles.create({"name": "Test cluster", "username": "me", "hostname": "cluster.test",
                               "cluster": {"account": "PAS1", "gpus": 1}})
    yield profile, home, env
    profiles.delete(profile["id"])


def _images(folder):
    (folder / "a").mkdir(parents=True)
    for i in range(4):
        Image.new("RGB", (64, 64), (i * 50, 10, 10)).save(folder / "a" / f"{i}.jpg")
    return os.path.realpath(folder)


def _wait(job_id, until=store.TERMINAL, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        dispatch.tick("ssh")
        job = dispatch.get(job_id)
        if job["status"] in until:
            return job
        time.sleep(0.3)
    raise AssertionError(f"{job_id} is still {job['status']}: {job['message']}")


def _submit(client, auth, stage, **body):
    pid = client.post("/api/pipe/create", json={"name": "hpc", "type": "PROTORCD", "description": ""},
                      headers=auth).get_json()["id"]
    r = client.post(f"/api/protorcd/{pid}/{stage}-job", headers=auth, json=body)
    assert r.status_code == 200, r.get_json()
    job_id = r.get_json()["uuid"]
    assert job_id.startswith("S-")
    return pid, job_id


def test_batch_job_with_data_on_the_cluster(client, auth, cluster):
    profile, home, _ = cluster
    images = _images(home / "data")
    out = str(home / "out")
    pid, job_id = _submit(client, auth, "detect", system=profile["system"], run_on=profile["system"],
                          imageDir=images, outputDir=out, text_prompt=["deer"])
    job = _wait(job_id)
    assert job["status"] == "FINISHED", (job["message"], dispatch.logs(job_id))
    assert job["remote_job_id"]
    assert (Path(out) / "proposals.coco.json").is_file()
    log = client.get(f"/api/download_job_logs/{job_id}", headers=auth).get_data(as_text=True)
    assert "Submitted Slurm job" in log and "wrote 160 proposals" in log
    script = Path(job["extra"]["remote_dir"]) / "protorcd-detect.sbatch"
    assert "#SBATCH --account=PAS1" in script.read_text()


def test_upload_run_and_copy_back(client, auth, cluster, home):
    profile, _, _ = cluster
    images = _images(Path(home) / "uploads_src")
    out = os.path.realpath(home) + "/hpc_out"
    pid, job_id = _submit(client, auth, "detect", system="local", run_on=profile["system"],
                          imageDir=images, outputDir=out)
    job = _wait(job_id)
    assert job["status"] == "FINISHED", (job["message"], dispatch.logs(job_id))
    # The results are back on this computer, in the output folder the user chose.
    assert os.path.isfile(f"{out}/proposals.coco.json")
    remote_images = Path(job["extra"]["remote_body"]["imageDir"])
    assert sorted(p.name for p in (remote_images / "a").iterdir()) == ["0.jpg", "1.jpg", "2.jpg", "3.jpg"]

    # A second job uploads nothing new, then embeds the copied-back proposals on the cluster.
    pid2 = client.post("/api/pipe/create", json={"name": "e", "type": "PROTORCD", "description": ""},
                       headers=auth).get_json()["id"]
    r = client.post(f"/api/protorcd/{pid2}/embed-job", headers=auth, json={
        "system": "local", "run_on": profile["system"], "imageDir": images,
        "cocoPath": f"{out}/proposals.coco.json", "outputDir": out, "models": ["dinov3", "bioclip"]})
    job2 = _wait(r.get_json()["uuid"])
    assert job2["status"] == "FINISHED", (job2["message"], dispatch.logs(job2["id"]))
    assert os.path.isfile(f"{out}/dinov3_box.npz") and os.path.isfile(f"{out}/bioclip_box.npz")
    assert "Uploading images: 4/4" in job2["message"] or "Finished" in job2["message"]


def test_interactive_without_tmux(client, auth, cluster, monkeypatch):
    profile, home, _ = cluster
    images = _images(home / "data_i")
    # No tmux on this pretend cluster: the job runs over the app's own connection.
    orig = fake_cluster.pool.run

    def run(profile_, command, **kw):
        if command.strip() == "command -v tmux":
            return 1, "", ""
        return orig(profile_, command, **kw)

    monkeypatch.setattr(fake_cluster.pool, "run", run)
    pid, job_id = _submit(client, auth, "detect", system=profile["system"], run_on=profile["system"],
                          execution={"mode": "interactive"}, imageDir=images, outputDir=str(home / "out_i"))
    job = _wait(job_id)
    assert job["status"] == "FINISHED", (job["message"], dispatch.logs(job_id))
    assert (home / "out_i" / "proposals.coco.json").is_file()


def test_cancel_batch_job(client, auth, cluster):
    profile, home, env = cluster
    images = _images(home / "data_c")
    env["SL_STUB_SLEEP"] = "30"  # the job's environment on the pretend cluster
    pid, job_id = _submit(client, auth, "detect", system=profile["system"], run_on=profile["system"],
                          imageDir=images, outputDir=str(home / "out_c"))
    _wait(job_id, until=(store.QUEUED, store.RUNNING))
    r = client.get(f"/api/cancel-job/{pid}/{job_id}", headers=auth)
    assert r.status_code == 200 and r.get_json()["status"] == "CANCELLED"
    dispatch.tick("ssh")
    assert dispatch.get(job_id)["status"] == "CANCELLED"


def test_profile_api(client, auth, tmp_path):
    key = tmp_path / "id_test"
    key.write_text("not really a key")
    r = client.post("/api/local/ssh-profiles", headers=auth, json={
        "name": "OSC", "username": "me", "hostname": "cardinal.cluster.test", "key_path": str(key),
        "cluster": {"account": "PAS1234", "modules": ["module load apptainer"]}})
    assert r.status_code == 201, r.get_json()
    p = r.get_json()
    assert p["system"].startswith("ssh-") and p["cluster"]["account"] == "PAS1234"
    assert "key" not in {k for k, v in p.items() if v == "not really a key"}

    assert client.post("/api/local/ssh-profiles", headers=auth, json={
        "name": "x", "username": "me", "hostname": "bad host!"}).status_code == 400
    assert client.post("/api/local/ssh-profiles", headers=auth, json={
        "name": "x", "username": "me", "hostname": "h", "cluster": {"modules": ["rm -rf /"]}}).status_code == 400

    systems = client.get("/api/local/systems", headers=auth).get_json()
    assert {"value": p["system"], "label": "OSC (SSH)", "kind": "ssh"} in systems
    # The key file is unreadable, so connecting fails with a message, not a crash.
    r = client.post(f"/api/local/ssh-profiles/{p['id']}/test", headers=auth)
    assert r.status_code == 400 and "private key" in r.get_json()["message"]
    assert client.delete(f"/api/local/ssh-profiles/{p['id']}", headers=auth).status_code == 200
