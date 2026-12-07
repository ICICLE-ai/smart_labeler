# Smart Labeler Local

Run the ProtoRCD labelling pipeline on your own computer: no Tapis account, no sign-in, your own files, jobs on your own GPU, and, if you have one, jobs on an HPC cluster you reach with SSH.

Nothing is sent to the online Smart Labeler, Tapis or any other service. The app listens on `127.0.0.1` only, keeps its data in your user folder, and refuses network connections except to the clusters you add.

## What you need

- macOS, Linux or Windows. You don't need Python already installed: the installer below provides it.
- `git`, for the one-time setup of the job environments.
- For jobs on this computer, one of:
  - an NVIDIA GPU (Linux or Windows), or
  - an Apple-silicon Mac (Apple GPU, "MPS"), or
  - patience: the CPU works, but slowly.
- For cluster jobs: an SSH key that logs you in to a Slurm cluster with Apptainer or Singularity installed.
- A Hugging Face account with access to [SAM3](https://huggingface.co/facebook/sam3), whose weights are gated.
- The DINOv3 checkpoint, which Meta gives out [on request](https://ai.meta.com/dinov3/).

## Install

1. Install [uv](https://docs.astral.sh/uv/), a small installer for Python apps that also fetches Python itself:

   ```bash
   # macOS / Linux
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   ```powershell
   # Windows (PowerShell)
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

2. Open a new terminal, then install Smart Labeler from the [releases page](https://github.com/ICICLE-ai/smart_labeler/releases) (the `local-v…` releases). Each release shows the exact command, for example:

   ```bash
   uv tool install --python 3.12 "smart-labeler[triage] @ https://github.com/ICICLE-ai/smart_labeler/releases/download/local-v0.1.0/smart_labeler-0.1.0-py3-none-any.whl"
   ```

   You can also download the `.whl` file in your browser and give its path instead of the URL: `"smart-labeler[triage] @ ./smart_labeler-0.1.0-py3-none-any.whl"`.

To upgrade, run the newer release's command with `--force`. To uninstall, run `uv tool uninstall smart-labeler`. Your pipelines and settings stay in the data folder (see [Where things are](#where-things-are)).

### From a checkout of this repository

```bash
# 1. Build the browser app once (Node 18 or newer)
cd client && npm ci && SL_TARGET=local npm run build && cd ..

# 2. Install the app and its triage service
uv tool install --python 3.12 ".[triage]"      # or: pip install ".[triage]" in a Python 3.10+ venv
```

If you would rather not install it, `pip install -r server/requirements-local.txt` and run `python -m smart_labeler` from the repository root.

## Run

```bash
smart-labeler
```

This starts the app and opens it in your browser. The link it prints (`http://127.0.0.1:11112/_launch?k=...`) is what signs the browser in, so keep it private. Running `smart-labeler` again while the app is up just opens the browser again.

Options: `--port`, `--no-browser`, `--data-dir <folder>` (keep everything in one folder, e.g. on an external drive), and `--rotate-token` (signs out every open tab).

## Set up jobs on this computer (once)

```bash
smart-labeler setup-jobs         # several GB: PyTorch, SAM3, DINOv3, BioCLIP
smart-labeler download-models    # caches SAM3 and BioCLIP, then switches jobs to offline mode
```

- **`setup-jobs`** builds two Python environments, one per stage, because SAM3 and the embedding models need different versions of some packages. It installs the PyTorch build that fits your machine: CUDA 12.6, or CUDA 12.8 for the newest GPUs, on Windows and Linux; the Apple build on macOS; CPU otherwise. You can force a build with `--accelerator cu126|cu128|cpu|mac` and choose where the environments go with `--envs-dir`.
- **`download-models`** needs your Hugging Face token. Save it in the app first (menu ⋮ → **Access Key**), or set `HF_TOKEN`.
- **DINOv3 weights:** download the checkpoint and enter its path under **Settings → Jobs on this computer**.

Check the state of everything with `smart-labeler doctor`, or on the Settings page.

## Use it

1. **Settings → Folders.** By default the app may use your home folder. Add any other folder that holds images, such as an external drive, a data disk or `D:\`.
2. **Dashboard → New Pipeline.**
3. **Configure the jobs:**
   - **Data location:** *This computer*, or one of your clusters.
   - **Run on:** *This computer* (choose a device; *Automatic* is fine), or a cluster as a *batch job (sbatch)* or an *interactive* job (`srun`).
   - Submit the proposal job, then the embedding job(s). On this computer, an embedding job submitted while the proposal job is still running waits for it. Jobs keep running if you close the app, and their status is picked up when you start it again. Use the job's log and cancel buttons to follow or stop it.
4. **Human in the loop:** triage runs inside the app, on this computer. It reads the job outputs where they are; outputs on a cluster are fetched first.
5. **Review** the results in the annotator. The review file is written next to the outputs.

## HPC clusters over SSH

Add a cluster under **Settings → HPC clusters**:

- **Login details:** host name (or an alias from `~/.ssh/config`), user name, and the path of your private key. The key never leaves its file. If the key has a passphrase, you are asked for it when connecting; it decrypts the key for this run of the app and is not stored. `ssh-agent` keys work too.
- **Host key:** the first connection shows the host's fingerprint for you to confirm. Hosts already in your `~/.ssh/known_hosts` are recognised. A host whose key has changed is refused.
- **Slurm and container settings:** account, partition, GPUs, `module load` lines, and any extra Slurm options.

Where the data lives decides what happens:

- **Data already on the cluster** (data location = the cluster). The job reads it in place and writes its outputs there.
- **Data on this computer, run on the cluster.** Images and inputs are uploaded into `<working folder>/smart_labeler/` on the cluster. Only new or changed files are sent. The outputs are copied back into your output folder when the job ends.

Each job gets a folder on the cluster holding its script and log. It uses the same container images as the "Run it yourself" scripts.

- **Batch** jobs are submitted with `sbatch` and polled with `squeue` and `sacct`.
- **Interactive** jobs run `srun --pty` inside `tmux` on the login node, so they survive the app closing. If the cluster has no `tmux`, the job runs over the app's own connection and stops if that connection drops.

Your Hugging Face token is sent to the cluster only if you turn on **Send my Hugging Face token** for that cluster. Even then it never goes into a file or onto a command line, but Slurm administrators can see job environments.

Not supported yet: logins that need a password or a one-time code (MFA), and `ProxyCommand`. One jump host is supported.

## What stays on your computer

| Hosted Smart Labeler | Smart Labeler Local |
|---|---|
| Tapis login | One local user. The launch link signs the browser in. |
| Tapis Files | Your folders (only those allowed), or the cluster over SFTP |
| Tapis Jobs | Processes on this computer, or Slurm over SSH |
| Tapis Vault | Your system keychain, or a file only you can read |
| PostgreSQL | SQLite in your data folder |
| Hosted triage service | The same service, inside the app, on `127.0.0.1` |
| SAM3 assist in the annotator, PATRA, help pages | Not available |

How the app makes sure nothing leaks:

- The server binds to `127.0.0.1`.
- It answers only to `127.0.0.1` and `localhost` host names, which blocks DNS-rebinding pages.
- Every API call must carry the launch token.
- A Content-Security-Policy stops the browser from loading or sending anything to another site.
- A network guard inside the server refuses any connection that is not to this computer or one of your clusters.
- In offline mode, the job environments get the same guard and Hugging Face's offline switches, so a job cannot download anything either.

The only commands that use the internet are `setup-jobs` and `download-models`, and only when you run them.

## Where things are

`smart-labeler doctor` prints these folders:

- **Data folder:**
  - macOS: `~/Library/Application Support/SmartLabeler`
  - Linux: `~/.local/share/SmartLabeler`
  - Windows: `%LOCALAPPDATA%\ICICLE\SmartLabeler`
- **What it holds:**
  - the database (`smart_labeler.db`)
  - each job's folder and log (`jobs/<id>/`)
  - triage sessions (`triage/`)
  - the job environments (`envs/`)
- **Settings, the launch token and trusted host keys:** in the config folder.

## For developers

- **How it is built:** the same server code runs both deployments. Setting `SMART_LABELER_MODE=local` (which `smart-labeler` does) swaps Tapis for the pieces in `server/local/`:
  - `security.py`: who may call the API
  - `files/`: this computer, and SFTP
  - `jobs/`: local processes and Slurm over SSH
  - `ssh/`: profiles, sessions and host keys
  - `triage_runner.py`, `netguard.py` and `webapp.py`

  Hosted mode is unchanged.
- **Tests:**

  ```bash
  pip install -r server/requirements-local.txt pytest
  python -m pytest server/tests/local
  ```

  They run a whole pipeline (stub jobs, real triage) and check that nothing left the machine.
- **Client:**
  - `SL_TARGET=local npm run build` makes a static single-page build that reads its settings from `/config.json`.
  - `npm run build` is the hosted build, as before.
- **Releases:**
  - Set `__version__` in `smart_labeler/__init__.py`, then push a tag `local-v<version>`.
  - `.github/workflows/release-local.yml` builds the wheel with the single-page app inside. It installs it with uv on Linux, macOS and Windows, checks that the app starts and serves its pages (`smart_labeler/smoke.py`), and then publishes a GitHub pre-release with the wheel and its SHA-256.
  - Run the workflow by hand to get the wheel without releasing anything.
  - The `local-v` tags keep these releases apart from the hosted app's `vX.Y.Z` releases, which stay "latest".
  - A wheel build fails unless `client/build/client/index.html` exists (`hatch_build.py`), so a hosted client build cannot be shipped by mistake.
