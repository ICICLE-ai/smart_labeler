# Smart Labeling Service for Object Detection

An HPC-backed pipeline for object detection with two workflows: the 7-step **Class supports** approach and **ProtoRCD**, which combines SAM3 proposals, image embeddings, and human-in-the-loop triage. Also includes a dedicated **Semantic Segmentation** pipeline for polygon and pixel-mask annotation with SAM3-assisted labeling.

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

### Running Your First Detection Pipeline — Class Supports

A complete walkthrough from raw images to labeled detections using the Class supports approach. For ProtoRCD, see [How to Run a ProtoRCD Pipeline](#how-to-run-a-protorcd-pipeline).

#### Prerequisites

- Access to a Tapis-connected HPC system (Pitzer, Expanse, Ascend, or Cardinal)
- A Tapis account and access to your own Slurm allocation on the selected HPC system.
- A directory of images on a Tapis filesystem
- (Optional) A Hugging Face token for gated models such as SAM3 or BioClip

#### Getting Started

Navigate to the home page and click **Get Started** or **Dashboard**.

![Home Page](./docs/images2/home_page_sl.png)

From the dashboard you can create a new pipeline or resume an existing one.

![Dashboard](./docs/images2/dashboard_sl.png)

Click **New Pipeline**, enter a pipeline name, and enter **your own Slurm account**—the allocation you are authorized to use on the selected HPC system. Jobs may be rejected if you enter an account you cannot use. In **Detection approach**, choose **Class supports** for the seven-step workflow below, or **ProtoRCD (human-in-the-loop)** for the proposal, embedding, and triage workflow described after it. This choice determines the pipeline workflow and cannot be changed later. Add an optional description and click **Create & Open**.

![Create a ProtoRCD pipeline](./docs/images/protorcd/new_pipeline_proto_rcd_public.png)

The account shown in the screenshot is an example. Use your own authorized Slurm allocation when you create the pipeline. If you do not have an allocation on the system you plan to use, request access from your HPC provider before submitting jobs.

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

### How to Run a ProtoRCD Pipeline

ProtoRCD is a separate detection workflow. It first creates candidate object proposals with SAM3, computes image embeddings for those proposals, then asks you to label a calibration batch and any proposals the triage service cannot decide confidently. When creating the pipeline, choose **ProtoRCD (human-in-the-loop)** under **Detection approach**. Enter **your own Slurm account**: that is the allocation charged for the pipeline’s HPC jobs, and jobs can be rejected if you do not have access to it. The detection approach is fixed after pipeline creation.

![Create a ProtoRCD pipeline and enter your own Slurm account](./docs/images/protorcd/new_pipeline_proto_rcd_public.png)

1. **Configure proposal generation.** On **Configure ProtoRCD jobs**, use the **Proposal generation** card. Choose the HPC system, the directory containing your images, and an output directory for the proposals file. Enter one-word SAM3 text prompts for the objects to find. The other detection settings control how proposals are produced: detector confidence filters SAM3 boxes, the export score threshold filters proposals passed to triage, and NMS IoU merges overlapping boxes. If you enable tiling for large images, set the batch size; segmentation masks can also be exported when the embedding configuration needs mask regions. The job writes a COCO proposals file named **proposals.coco.json** in the selected output directory.

2. **Choose a run method for each job.** The two choices appear on both the proposal and embedding cards. You can submit one job with Tapis and run the other yourself, or use the same method for both.

   **Submit with Tapis** submits the configured job through Smart Labeler to the HPC system selected on the card. After the required fields are valid, submit the job in the card and follow its reported status in Smart Labeler. See [How to Check Job Status and Logs](#how-to-check-job-status-and-logs) for checking progress and logs.

   ![Proposal generation card with Submit with Tapis selected](./docs/images/protorcd/submit_with_tapis.png)

   **Run it yourself** prepares batch and interactive scripts from the settings you entered. Use the generated-scripts panel to choose the batch or interactive option, then run it yourself on a login node of the selected HPC system. In this mode, Smart Labeler prepares the scripts but does not submit the job for you; you are responsible for launching it and checking that it finishes. The panel also shows where the job writes its output.

   ![Run it yourself panel showing batch and interactive script options](./docs/images/protorcd/run_it_yourself_commands_compact.png)

3. **Configure embedding generation after proposals are ready.** In the **Embedding generation** card, select **DINOv3**, **BioCLIP**, or both. Point it to the same image directory as the proposal job, select that job’s proposals file, and choose an output directory. DINOv3 and BioCLIP must embed the same proposals file. If you select both models for one job, they run one after another; separate jobs let you run models in parallel. The output is one NPZ embedding file per model, keyed to the proposals.

   Use **Crop region** to choose which proposal area is embedded, and set the batch size for crops processed per forward pass. The remaining model fields select stored precision, DINOv3 size and input size, and the DINOv3 weights file on the HPC system. Choose weights that match the selected DINOv3 size. The job writes one NPZ file per model, keyed by annotation ID, with a name based on the model and crop region.

   ![Embedding generation settings for DINOv3 and BioCLIP](./docs/images/protorcd/embedding_job_form.png)

4. **Review resource and advanced settings.** Expand **HPC resources** on the job card to set nodes, cores per node, memory, and maximum run time for that job. The defaults are shown in the form; adjust them to fit your allocation and workload. In the proposal card, **More options** also exposes minimum and maximum box sizes, an optional ProtoRCD SAM3 YAML config, log level, model compilation, and checkpoint controls such as restarting or keeping a partial checkpoint. The values entered in the form override the optional YAML configuration.

   ![Advanced proposal settings and HPC resource fields](./docs/images/protorcd/advanced_hpc_resources.png)

5. **Skip job generation when you already have the files.** Expand **Already have proposals and embeddings?** instead of running the two jobs. Select the HPC system and provide the image directory, COCO proposals file, and DINOv3 and BioCLIP embedding files. Choose **Update files** to validate the paths, then continue to human-in-the-loop triage. The embeddings must correspond to the proposals file and image set you provide.

6. **Label the calibration proposals.** Open **Human in the loop** and label the random calibration batch before triage starts making automatic decisions. Select a class, then label each proposal with that class or **Background** if it is not an object of interest. Use the image/crop controls to inspect proposals at different crop widths and with image context when needed. You can add a class while labeling. Submit the batch when every proposal has a label; these human labels calibrate how confident triage must be before it decides on its own.

   ![Calibration batch showing proposal crop cards and label controls](./docs/images/protorcd/calibration_crops.png)

   The single-image calibration view also lets you move through the image list, jump to the next unlabelled image, label individual boxes, or mark the remaining proposals on that image as background.

7. **Work through deferred batches.** After calibration, triage automatically labels proposals it considers sufficiently certain and sends uncertain proposals to you in batches. Label each batch and submit it to let triage reassess the remaining proposals. The **Round**, **Labelled by you**, **Auto-decided**, and **Still deferred** cards summarize progress. The rounds table below records how many proposals you labelled, how many were auto-labelled or cleared as background, and how many remained deferred after each round. Continue until the page reports **Nothing left to review**; that means every proposal has been labelled by you, decided automatically, or cleared.

   ![Human-in-the-loop status showing that nothing is left to review](./docs/images/protorcd/human_loop_complete.png)

8. **Spot-check the automatic decisions.** When triage is done, set a sample size and select **Draw a sample** to label a random sample of auto-decided proposals. Smart Labeler compares your labels with triage’s decisions and reports the agreement and a 95% range for the estimated accuracy. If the result is not accurate enough for your use, add more rounds above and check another sample. Corrections made during spot-checking are included in the COCO export.

   ![Spot-check result with agreement and accuracy range](./docs/images/protorcd/spot_check_accuracy.png)

9. **Choose a final review or export path.**

   - **Open in the annotator** opens the full images so you can confirm boxes, fix labels or outlines, flag boxes for review, or delete them. By default, triage’s automatic decisions are flagged **Auto-Decided** and undecided proposals labelled **unknown** are included and flagged **Needs Review**; change these checkboxes before opening if you want different review content. Use the existing [Step 1 — Annotate Images](#step-1--annotate-images) instructions for the annotator controls. Edits are saved to a review file on the HPC system, which you can export from the annotator.
   - **Download COCO** downloads the current triage annotations as a COCO file. The export uses your labels first, then spot-check corrections, then triage decisions; proposals still deferred for human review are left out. Select **Include proposals labelled background** if you want background proposals in the export.
   - **Save next to the embeddings on HPC** writes the COCO export to the HPC filesystem near the embedding files, instead of downloading it to your computer.

   ![Human-in-the-loop review options, including opening the annotator](./docs/images/protorcd/human_loop_review_options.png)

   ![Download the COCO annotations or save them on HPC, and review per-round totals](./docs/images/protorcd/human_loop_export_rounds.png)

The screenshots show example settings and run results. Counts, accuracy, and the number of rounds depend on your images, prompts, and labels.

### How to Save and Download Annotations

Click **Save Annotations** to write to a remote Tapis path, or **Download** to export to your local machine. For ProtoRCD triage results, use **Download COCO** in [How to Run a ProtoRCD Pipeline](#how-to-run-a-protorcd-pipeline) or save the COCO file to HPC next to the embeddings.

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

The **Class supports** detection workflow is a linear seven-step pipeline. **ProtoRCD** uses a separate workflow: configure proposal and embedding jobs, label triage batches, then review or export. Pipeline state is persisted in a PostgreSQL database, and files are stored on Tapis-connected HPC filesystems.

```
Step 1: Annotate          → ground-truth bounding boxes (COCO JSON)
Step 2: Class Supports    → embedding tensors per object class (.npz)
Step 3: Patch Optimizer   → optimal crop size for the dataset
Step 4: Detection Config  → detection job configuration snapshot
Step 5: Proposals         → raw object proposals + optimal objectness threshold
Step 6: Classification    → maps proposals to class supports, submits job
Step 7: Results           → final labeled detections, ready to export

ProtoRCD: Configure jobs   → proposals and model embeddings on HPC
         Human in the loop → calibration, triage batches, spot-checks
         Review            → annotator review or COCO export
```

### Few-Shot Detection Approach

Rather than fine-tuning a model from scratch, Smart Labeler uses a **few-shot, embedding-based** approach:

1. **Class supports** are embedding vectors extracted from annotated examples of each object class.
2. A **proposer model** (e.g., SAM3, OWLv2) generates candidate bounding boxes across the query images.
3. An **embedder model** (e.g., DINOv3, BioClip) embeds each proposal crop.
4. Proposals are **matched against class supports** by cosine similarity — no per-dataset retraining required.

This makes the pipeline domain-agnostic: the same workflow applies to wildlife camera traps, satellite imagery, microscopy slides, or any other image dataset.

### Tapis Integration

ProtoRCD supports two ways to run its HPC jobs. **Submit with Tapis** sends the configured job to the HPC system selected in the Tapis-connected service. **Run it yourself** generates commands and scripts for you to run on the target system’s login node. In both cases, select an HPC system and use a Slurm account you are authorized to use there. The job forms also expose HPC resource settings such as nodes, cores, memory, and run time.

For Tapis-submitted workflows, Smart Labeler handles:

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
