# Smart Labeling Service for Object Detection

A 7-step HPC-backed pipeline for few-shot object detection — from interactive image annotation through class support generation, proposal visualization, and Tapis-powered job execution — built to work across any research domain. Also includes a dedicated **Semantic Segmentation** pipeline for polygon and pixel-mask annotation with SAM3-assisted labeling.

### License

[![License](https://img.shields.io/badge/License-BSD_3--Clause-blue.svg)](https://opensource.org/licenses/BSD-3-Clause)

**Tags:** AI4CI, CI4AI, Software

## References

- [Tapis v3 — HPC job execution framework](https://tapis-project.org)
- [Patra Model Registry — ICICLE AI model catalog](https://patra.pods.icicleai.tapis.io/)
- [SAHI — Slicing Aided Hyper Inference for small-object detection](https://github.com/obss/sahi)
- [COCO JSON format specification](https://cocodataset.org/#format-data)

## Project documentation

- [setup.md](./setup.md) — running the client and server locally
- [docs/LOCAL.md](./docs/LOCAL.md) — Smart Labeler Local: the ProtoRCD pipeline on your own computer, without Tapis (jobs on your GPU or on an HPC cluster over SSH)
- [CONTRIBUTING.md](./CONTRIBUTING.md) — how to contribute and what a pull request should contain
- [docs/TESTING.md](./docs/TESTING.md) — how a change is verified before merge and before deployment
- [docs/user-tests/](./docs/user-tests/) — the manual test record
- [docs/RELEASE_CHECKLIST.md](./docs/RELEASE_CHECKLIST.md) — the checklist to complete before a public release
- [docs/MAINTAINER_ROLES.md](./docs/MAINTAINER_ROLES.md) — maintainer responsibilities and decision rights
- [SECURITY.md](./SECURITY.md) — reporting a vulnerability
- [SEGMENTATION_README.md](./SEGMENTATION_README.md) — the semantic segmentation pipeline
- [packages/README.md](./packages/README.md) — the five publishable npm packages

## Acknowledgements

*National Science Foundation (NSF) funded AI institute for Intelligent Cyberinfrastructure with Computational Learning in the Environment (ICICLE) (OAC 2112606)*

## Issue reporting

Please open an issue at [github.com/OSU-SAI-Lab/smart-labeler/issues](https://github.com/OSU-SAI-Lab/smart-labeler/issues) with a description of the problem, steps to reproduce, and any relevant logs from the Tapis job status bar.

---

# Tutorials

### Running Your First Detection Pipeline

A complete walkthrough from raw images to labeled detections in 7 steps.

#### Prerequisites

- Access to a Tapis-connected HPC system (Pitzer, Expanse, Ascend, or Cardinal)
- A Tapis account. Jobs are charged to a Slurm allocation — either your own, or the shared community allocation that is filled in by default (see below).
- A directory of images on a Tapis filesystem
- (Optional) A Hugging Face token for gated models such as SAM3 or BioClip

#### Getting Started

Navigate to the home page and click **Get Started** or **Dashboard**.

![Home Page](./docs/images2/home_page_sl.png)

From the dashboard you can create a new pipeline or resume an existing one.

![Dashboard](./docs/images2/dashboard_sl.png)

Click **Create New Pipeline**, enter a pipeline name, select the job type (*Object Detection*), and provide a Slurm account. Click **Create New Job**.

![Create New Pipeline](./docs/images2/dashboard_new_pipeline_sl.png)


The **SLURM Account** field is pre-filled with `uot260`, a shared **community allocation** on **Expanse (SDSC)**. It is the quickest way to get started, but because it is shared, **data you upload under it can be seen by other users of the service**. For a private allocation of your own, use the request link in the form (it opens an email to the allocation contact), then enter your own account code. When you enter a different account, the form reminds you that jobs will be rejected if you do not have access to it.

In order to upload data from your system to HPC click on upload button.

![Upload Files](./docs/images2/upload_files.png)

#### Step 1 — Annotate Images

Open **Step 1 — Image Annotator** from the pipeline navigation bar.

![Annotator Interface](./docs/images/annotator/Annotator-initial.png)

In the **File Explorer** panel, select a compute system and enter the path to your image directory. Click **Get Images**.

![File Explorer](./docs/images/annotator/File-explorer.png)

Click any image thumbnail to open it in the canvas. Each filename shows a badge with its annotation count, plus a flag icon when any annotation on it is flagged. Use the **Annotated** and **Flagged** filter chips above the list to show only those images; the arrow keys then step through just the filtered images.

Draw a bounding box either way — there is no mode to switch:

- **Two clicks** — click one corner, then the opposite corner. The box previews under the cursor in between. Press **Enter** to close it at the previewed corner, or **Esc** to abandon it.
- **Click-drag** — press, drag, and release.

Each new box asks for its label. To skip that question, pick a label under **Label for new annotations** in the right panel (or type a new label name to start a new class). Every box you draw then takes that label straight away. Click the armed label again to go back to being asked.
![Add Label](./docs/images/annotator/add_label.png)
![Annotation Canvas](./docs/images/annotator/annotator.png)

Clicking an annotation in the right panel pans the canvas until that annotation is centred, without changing the zoom. Selecting a box on the canvas scrolls its row into view in the panel. Panning is bounded, so the image can no longer be dragged out of view at high zoom, and wheel zoom anchors on the pointer.

The **confidence** slider starts at the lowest score on the current image, so no annotation is hidden when the image opens. It resets for each new image. If new results arrive that score lower than anything already on the image (for example a SAM3 run at a lower detection confidence), the slider moves down to include them.

**Delete all** and **delete all with this label** ask for confirmation first, stating how many annotations will be removed from the current image. Nothing is written to disk until you save.

To use SAM3 assisted annotation, select **Single Click** mode, enter a label, then click an object in the image to auto-generate a box.

![SAM3 Single Click](./docs/images/annotator/SAM3-single-click.png)

Or use **Text Prompt** mode to run prediction over the whole image from a comma-separated label list.

![SAM3 Text Prompt](./docs/images/annotator/SAM3-text-prompt.png)

The **Detection Confidence** and **Mask Precision** set in the SAM3 dialog are applied to both Single Click and Text Prompt requests.

Or use **Exemplar Prompts** mode to first draw a box or a mask and click on find similar to run prediction over the image to find objects similar to it.

![Exemplar Prompt](./docs/images/annotator/SAM3-exemplar-prompts.png)
![Exemplar Prompt - Find Similar](./docs/images/annotator/SAM3-exemplar-find-similar.png)

When finished, click **Save Annotations** and choose a remote Tapis path to store the annotation file. See [How to Save and Download Annotations](#how-to-save-and-download-annotations).

#### Step 2 — Generate Class Supports

Open **Step 2 — Generate Class Supports**.

![Generate Class Supports](./docs/images/class_supports/generate_class_support.png)

Enter a job name, select Proposer and Embedder models from the Patra catalog, and set crop/patch sizes (e.g. `[2048, 1024, 512]`). Click **Submit** and monitor job progress in the pipeline status bar.

Before the job is sent to HPC, Smart Labeler checks with Tapis that the image and annotation paths exist and that you can read them, and that you have access to the output directory (it does not need to exist yet). If any path is unusable, the job is **not submitted** and one message lists every path that is wrong. See [Job Submission Checks](#job-submission-checks).

#### Step 3 — Optimize Patch Size

Open **Step 3 — Optimize Patch Size** once the Step 2 job finishes. Use the File Explorer to navigate your images. Click each result file in the right panel to compare ground-truth vs. predicted boxes for each crop size.

![Optimize Patch Size](./docs/images/class_supports/optimize_patch_size.png)

Check the **IoU Graph** to identify which patch size produces the highest scores.

![IoU Graph](./docs/images/class_supports/optimize_patch_size_graph.png)

Note the optimal patch size and proceed to the next step.

#### Step 4 — Configure Detection Job

Open **Step 4 — Configure Detection Job**. Enter a configuration name, provide a query image path or directory, select models and thresholds, and optionally enable SAHI tiling. Click **Submit** to queue the detection job. The query image path and the output directory are checked before submission, as in Step 2.

![Configure Detection Job](./docs/images/proposals/configure_detection_job.png)

![Configure Detection Job — Advanced](./docs/images/proposals/configure_detection_job_2.png)

![Configure Detection Job — HPC configuration](./docs/images2/proposal_config_3.png)

#### Step 5 — Visualize Proposals

Open **Step 5 — Visualize Proposals** once the detection job completes. Select a proposal file from the right panel. Drag the objectness threshold slider to filter boxes in real time.

![Visualize Proposals](./docs/images/proposals/visualize_proposals.png)

Use the **Objectness Score Graph** to find a natural cutoff point.

![Objectness Score Graph](./docs/images/proposals/visualize_proposals_graph.png)

Click **Save** to store the threshold for use in classification.

#### Step 6 — Configure Classification Job

Open **Step 6 — Configure Classification Job**. Give the job a **Job Name**, add one or more Proposal → Class Support tensor mappings using the **Add Mapping** button, set a similarity threshold, and click **Submit**.

- The **class support** dropdown only offers files built with the same embedding model (e.g. DINOv3, BioClip) as the selected proposal tensor, since embeddings from different models cannot be compared. Changing the proposal clears a class support that no longer matches. If no class support file uses the proposal's embedder, every file is offered and the row says so.
- The section warns before you submit if a mapping is missing either file, or if the same proposal tensor is mapped twice, naming the rows to fix.
- The classification job keeps its own name; submitting it no longer renames the proposal configuration it runs against.

![Configure Classification Job](./docs/images/classification/configure_classification_job.png)

#### Step 7 — Review Results

Open **Step 7 — Object Classification**. Select a result file from the right panel and navigate images using the File Explorer. Drag the similarity threshold slider to filter results in real time. Click **Download** to export as COCO JSON or pipeline-native JSON.

![Classification Results](./docs/images/classification/visualize_classifications.png)

---

# How-To Guides

### How to Import Existing Annotations

1. In the **Image Annotator** (Step 1), click **Import Annotations**.
2. Choose **Browse** to upload a local file, or enter a remote Tapis filesystem path.
3. Select the file format (**COCO JSON** or **Default JSON**) using the Format Switch.

![Import Annotations](./docs/images/annotator/import_annotations.png)

After the import, a summary dialog reports how many images, annotations and labels the file contains, and how many of them landed on the images currently loaded:

- **Annotations imported** — the file matched your loaded images.
- If some entries belong to folders you have not opened yet, the dialog lists those folders' full paths. Paste one into **Source Image Directory** in the File Explorer and its annotations are applied.
- **Nothing to import** or **Import failed** — the dialog explains why, including when the file looks like the other format, with sample image paths from the file and from the explorer so a path mismatch is easy to spot.

You can import several files in one session. Each import is layered on top of the previous ones (later files win for the same image), and saving keeps the annotations for folders you never opened. The format of the pipeline's own annotation file is detected from its contents when the annotator opens, so a file saved in a different format still loads. An import you start yourself is never overwritten by the pipeline's annotation file loading late.

### How to Save and Download Annotations

Click **Save Annotations** to write to a remote Tapis path, or **Download** to export to your local machine.

![Save Annotations](./docs/images/annotator/save_annotations.png)

![Download Annotations](./docs/images/annotator/download_annotations.png)

Both options support **COCO JSON** and **Default JSON** formats via the Format Switch.

In **Save As**, click **Browse** to pick a folder on the system. The filename is filled in as `annotation_<YYYYMMDD-HHMMSS>.json` (or `.coco.json` in COCO mode). Switching the format updates the extension of a generated name but leaves a name you typed yourself alone. The annotation file can be on a different system from the images; Smart Labeler reads it back from the system it was saved to.

If a save fails, the message says why and names the folder and system — most often a **403**, meaning you do not have write access to that folder, so pick another one. The Save As dialog stays open on a failed save, and the pipeline is not pointed at a file that was never created.

### How to Resume a Pipeline

From the **Dashboard**, use the search or filter controls to locate your pipeline. Click **Goto** to re-enter at the last completed step.

![Existing Pipelines](./docs/images2/dashboard_existing_pipeline_sl.png)

### How to Delete a Pipeline

From the **Dashboard**, click the delete icon on the pipeline card. The pipeline is deleted immediately — there is no confirmation step. If the pipeline cannot be deleted, a **Pipeline not deleted** message explains why (with the error code, or that the server could not be reached) and the pipeline stays in the list.

### How to Check Job Status and Logs

The **pipeline status bar** appears at the top of every step. Right-click any step chip to open the context menu.

![Status Bar](./docs/images/status_bar/status_bar.png)

![Status Bar Options](./docs/images/status_bar/status_bar_options.png)

- Select **Get Status** to poll the Tapis job and view status, condition, and last message.

![Get Status Modal](./docs/images/status_bar/status_bar_get_status.png)

- Select **Get Tapis Logs** to fetch and display `tapisjob.out` from the HPC run.

![Application Logs](./docs/images/status_bar/status_bar_application_logs.png)

### How to Use SAHI Tiling for Small Objects

Enable SAHI when your images are large and objects are small (e.g., aerial imagery, microscopy).

1. In **Step 2** or **Step 4**, toggle the **SAHI** switch.
2. Set a **Tile Size** (pixels) — a good starting point is `960`.
3. Set an **Overlap Ratio** (e.g. `0.25`) so adjacent tiles share context.
4. Submit as normal. Inference runs on each tile and results are merged with NMS.

### How to Set Up Hugging Face Access

Some models used by Smart Labeler (SAM3, DINOv3) are gated on Hugging Face and require an account, approved access, and a personal token. Complete all four steps in order.

#### Step 1 — Create a Hugging Face Account

Go to [huggingface.co](https://huggingface.co) and click **Sign Up**. Enter your email, choose a username and password, and verify your email address. Complete your profile (name, organization if applicable).

> **Tip:** Use a professional or institutional email address — it improves your chances of approval for gated models. If you already have an account, skip to Step 2.

#### Step 2 — Request Access to SAM3 and DINOv3

SAM3 and DINOv3 are gated models hosted by Meta. You must agree to their usage terms before you can use them. Approval for one model does **not** grant access to the other — request each separately.

**SAM3**

1. Open the SAM3 model page: [huggingface.co/facebook/sam3](https://huggingface.co/facebook/sam3)
2. Click **Request Access** and fill in your details (first name, last name, date of birth, country, affiliation, job title).
3. Accept the Meta Privacy Policy terms and click **Submit**.
4. You will see a confirmation that your request is pending review.
5. Once approved, the model page shows: *"Gated model — You have been granted access to this model."*

**DINOv3**

1. Open the DINOv3 model page: [huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m](https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m)
2. Repeat the same access request process as for SAM3.

> **Tip:** You will receive an email when approved. Check your spam folder if you don't see it after 24 hours.

#### Step 3 — Generate a Hugging Face Access Token

Once your access requests are approved, generate an API token so Smart Labeler can authenticate model downloads on your behalf.

1. Navigate to your token settings: [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens)
2. Click **+ Create new token**.
3. Set the **Token Type** to **Read** and give it a descriptive name (e.g., `ICICLE-TapisAccess`).
4. Click **Create token** and copy the value immediately — it is only shown once.

> **Warning:** Treat your token like a password. Do not share it or commit it to a repository. If you lose it, revoke it and generate a new one from the same settings page.

#### Step 4 — Add the Token in ICICLE / Tapis

With your token ready, add it to your ICICLE/Tapis credentials so it can be injected securely into HPC jobs.

1. Log in to your ICICLE/Tapis account.
2. Navigate to the **Settings** section indicated by 3 dots on the dashboard.
![Settings](./docs/images2/hf/dashboard_settings.png)
3. Click on Access Key.
4. Paste your token and save.
5. Click on Revoke token to permanently delete the token.
![Add or revoke token](./docs/images2/hf/add_or_revoke_hf.png)

---

### How to Use a Gated Hugging Face Model

Some models (e.g. DinoV3, certain SAM variants) require a Hugging Face token.

![Add token](./docs/images2/hf/gated_model_support.png)

1. When selecting a model in the Patra catalog, a prompt appears asking for your HF token.
2. Enter the token — it is stored securely in **Tapis Vault** and never exposed in logs.
3. On subsequent submissions the token is retrieved automatically from Vault and injected as `HF_TOKEN`.
4. Click **How to create one** to know how to create a Hugging Face token.
5. Click on the Request access link to be redirected to the exact model link.

### How to Export Results

1. In **Step 7**, click the **Download** icon in the results panel.
2. Choose **COCO JSON** for compatibility with tools like CVAT, Roboflow, or MMDetection.
3. Choose **Default JSON** for re-importing into a Smart Labeler pipeline.
4. Optionally save directly to a remote Tapis path instead of a local download.

---

# Explanation

### Pipeline Architecture

Smart Labeler is structured as a linear 7-step pipeline where each step produces outputs consumed by the next. The pipeline state is persisted in a PostgreSQL database and files are stored on Tapis-connected HPC filesystems, so work is never lost between sessions.

```
Step 1: Annotate          → ground-truth bounding boxes (COCO JSON)
Step 2: Class Supports    → embedding tensors per object class (.npz)
Step 3: Patch Optimizer   → optimal crop size for the dataset
Step 4: Detection Config  → detection job configuration snapshot
Step 5: Proposals         → raw object proposals + optimal objectness threshold
Step 6: Classification    → maps proposals to class supports, submits job
Step 7: Results           → final labeled detections, ready to export
```

### Few-Shot Detection Approach

Rather than fine-tuning a model from scratch, Smart Labeler uses a **few-shot, embedding-based** approach:

1. **Class supports** are embedding vectors extracted from annotated examples of each object class.
2. A **proposer model** (e.g., SAM3, OWLv2) generates candidate bounding boxes across the query images.
3. An **embedder model** (e.g., DINOv3, BioClip) embeds each proposal crop.
4. Proposals are **matched against class supports** by cosine similarity — no per-dataset retraining required.

This makes the pipeline domain-agnostic: the same workflow applies to wildlife camera traps, satellite imagery, microscopy slides, or any other image dataset.

### Tapis Integration

All compute-intensive steps run as **Tapis v3 batch jobs** on HPC clusters. Smart Labeler handles:

- Job definition and submission via the Tapis API
- Real-time status polling surfaced in the pipeline status bar
- Secure credential injection (Hugging Face tokens via Tapis Vault)
- File I/O through the Tapis Files API, keeping all data on the user's allocated storage

### Job Submission Checks

HPC jobs fail minutes after submission, long after you have moved on, so Smart Labeler catches the common problems before anything is sent:

- **Paths are checked first.** Each input path must exist and be accessible to you. An output directory may be missing (the job creates it), but one that exists must be accessible. The message says, for each path, whether it *does not exist* or *you do not have access*, and suggests the **Browse** button to pick a valid one.
- **A failed submission is reported as one.** A job is only shown as submitted when Tapis returns a job ID. Otherwise you see the reason from Tapis (bad path, no allocation, expired sign-in) and stay on the current step.
- **Checks never block on an outage.** If Tapis itself cannot be reached during the check, the submission goes ahead rather than being blocked by a problem on our side.

### SAM3 Inference Service

SAM3 (Segment Anything Model 3) runs as an **external microservice** separate from the HPC jobs. It is called synchronously during interactive annotation in Step 1. Two modes are supported:

- **Single Click** — user clicks a point on an object; SAM3 returns a bounding box.
- **Text Prompt** — user provides class names; SAM3 runs open-vocabulary detection across the full image.

Both modes optionally apply **SAHI tiling**, which partitions the image into overlapping crops before inference and merges the results — significantly improving recall for small or dense objects.

### Patra Model Registry

Proposer and embedder models are selected from the live **ICICLE AI Patra** model catalog. This means new models can be added to the catalog without any changes to Smart Labeler itself. Full model cards are accessible in-app via the info icon next to each model entry.

Calls to Patra and to the Tapis Vault (for Hugging Face tokens) go through the Smart Labeler backend rather than straight from the browser, so they are not affected by those services' CORS settings.

---