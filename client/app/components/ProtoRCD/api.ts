// Types and backend calls for ProtoRCD pipelines.
//
// The HPC jobs (one proposal job, then any number of embedding jobs) are submitted
// through this app's backend (/protorcd/...), which also brokers the triage session:
// it copies the jobs' outputs to the triage service and hands back a WebSocket URL
// carrying a token for that one session.
// The message shapes below mirror jobs/protorcd/triage/triage_service/schemas.py.
import { getBaseURL } from "~/utils/utils";

// ── Job configuration ─────────────────────────────────────────────────────────
export interface HPCResources {
   node_count: number;
   cores_per_node: number;
   memory_mb: number;
   max_minutes: number;
}

export type LogLevel = "DEBUG" | "INFO" | "WARNING" | "ERROR";

/** Torch device. "auto" and "mps" (Apple GPUs) are for jobs on this computer in Smart Labeler Local. */
export type Device = "auto" | "cuda" | "mps" | "cpu";

/**
 * Smart Labeler Local only: where a job runs ("local" = this computer, or an SSH
 * profile's system id), and for SSH profiles, whether through sbatch or an
 * interactive srun session. Absent for Tapis jobs.
 */
export interface RunTarget {
   run_on?: string;
   execution?: { mode: "batch" | "interactive" };
}

/** Every option of jobs/protorcd/detect/run_detect.py; paths are on `system`. */
export interface DetectConfig extends HPCResources, RunTarget {
   name: string;
   system: string;
   imageDir: string;
   outputDir: string;
   /** SAM3 prompts; older records hold one string. */
   text_prompt: string[] | string;
   confidence_threshold: number;
   score_threshold: number;
   nms_iou_threshold: number;
   batch_size: number;
   use_sahi: boolean;
   crop_size: number;
   overlap: number;
   overlap_h: number | null;
   overlap_w: number | null;
   min_box_size: number | null;
   max_box_size: number | null;
   containment_thresh: number;
   area_ratio_thresh: number;
   return_masks: boolean;
   compile_model: boolean;
   device?: Device;
   /** Optional ProtoRCD SAM3 YAML config; the options above override it. */
   config_path: string;
   overwrite: boolean;
   keep_partial: boolean;
   log_level: LogLevel;
}

export type EmbedModel = "dinov3" | "dinov3_debiased" | "bioclip";

export const EMBED_MODELS: { value: EmbedModel; label: string }[] = [
   { value: "dinov3", label: "DINOv3" },
   { value: "dinov3_debiased", label: "DINOv3 (positionally debiased)" },
   { value: "bioclip", label: "BioCLIP" },
];

export const embedModelLabel = (model: string) => EMBED_MODELS.find((m) => m.value === model)?.label ?? model;

export interface EmbedConfig extends HPCResources, RunTarget {
   name: string;
   system: string;
   imageDir: string;
   cocoPath: string;
   outputDir: string;
   models: EmbedModel[];
   region: "box" | "mask";
   batch_size: number;
   dtype: "float32" | "float16";
   dinov3_model_size: "small" | "base" | "large" | "hugeplus";
   dinov3_image_size: number;
   dinov3_weights: string;
   device: Device;
   svd_components: number;
   overwrite: boolean;
   log_level: LogLevel;
}

export interface TriageConfig {
   labels: string[];
   seed: number;
   batch_size: number;
   calibration_size: number;
   max_rounds: number;
}

const HPC_DEFAULTS: HPCResources = { node_count: 1, cores_per_node: 8, memory_mb: 64800, max_minutes: 210 };

export const DETECT_DEFAULTS: Omit<DetectConfig, "system" | "imageDir" | "outputDir"> = {
   ...HPC_DEFAULTS,
   name: "ProtoRCD proposals",
   text_prompt: "visual",
   confidence_threshold: 0.2,
   score_threshold: 0.4,
   nms_iou_threshold: 0.4,
   batch_size: 4,
   use_sahi: false,
   crop_size: 1008,
   overlap: 0.25,
   overlap_h: null,
   overlap_w: null,
   min_box_size: null,
   max_box_size: null,
   containment_thresh: 0.85,
   area_ratio_thresh: 0.6,
   return_masks: false,
   compile_model: false,
   config_path: "",
   overwrite: false,
   keep_partial: false,
   log_level: "INFO",
};

export const EMBED_DEFAULTS: Omit<EmbedConfig, "system" | "imageDir" | "cocoPath" | "outputDir"> = {
   ...HPC_DEFAULTS,
   name: "ProtoRCD embeddings",
   models: ["dinov3", "bioclip"],
   region: "box",
   batch_size: 16,
   dtype: "float32",
   dinov3_model_size: "hugeplus",
   dinov3_image_size: 1024,
   dinov3_weights: "",
   device: "cuda",
   svd_components: 500,
   overwrite: false,
   log_level: "INFO",
};

// ── Running a stage yourself (scripts instead of Tapis) ────────────────────────
export type RunMode = "tapis" | "script";

/** Slurm and Apptainer settings for a self-run script (ProtoRCDClusterSettings). */
export interface ClusterSettings {
   account: string;
   partition: string;
   gpus: number;
   /** One Slurm flag each, e.g. --qos=normal. */
   extra_options: string[];
   /** `module ...` commands run first, e.g. module load singularitypro. */
   modules: string[];
   /** Empty for the default image of the stage. */
   image: string;
   sif_dir: string;
}

/** Sensible starting points per system; the user can change all of them. */
export function clusterDefaults(system: string, account: string): ClusterSettings {
   const expanse = system.startsWith("expanse");
   return {
      account,
      partition: expanse ? "gpu-shared" : "",
      gpus: 1,
      extra_options: [],
      modules: expanse ? ["module load singularitypro"] : [],
      image: "",
      sif_dir: "$HOME/.protorcd/images",
   };
}

export type Stage = "detect" | "embed";

export interface StageScript {
   id: string;
   stage: Stage;
   created: string;
   config: DetectConfig | EmbedConfig;
   cluster: ClusterSettings;
   /** Files the stage writes, as paths on the system. */
   outputs: string[];
}

export const TRIAGE_DEFAULTS: TriageConfig = {
   labels: [],
   seed: 0,
   batch_size: 50,
   calibration_size: 100,
   max_rounds: 10,
};

export interface EmbedJob {
   job_id: string;
   config: EmbedConfig;
   submitted: string;
}

/** Proposals and embeddings the user already has, made outside this pipeline's jobs. */
export interface TriageFiles {
   system: string;
   imageDir: string;
   cocoPath: string;
   dinov3Path: string;
   bioclipPath: string;
   /** Where exports are saved; empty means next to the BioCLIP file. */
   outputDir: string;
}

/** The files a triage session is built from: the user's own files when set, else picked
 * by the backend from finished embed jobs. */
export interface TriageInputs {
   system: string;
   image_dir: string;
   coco: string;
   dinov3: string;
   bioclip: string;
   output_dir: string;
   /** null when the files are the user's own. */
   job_ids: { dinov3: string; bioclip: string } | null;
}

export interface TriageReadiness {
   ready: boolean;
   inputs: TriageInputs | null;
   problem: string | null;
}

/** What goes into the annotator's starting file. */
export interface ReviewOptions {
   /** Flag auto-decided boxes nobody checked; removing the flag confirms one. */
   flagAuto: boolean;
   /** Add proposals the triage did not decide, labelled "unknown" and flagged Needs Review. */
   includeUndecided: boolean;
   includeBackground: boolean;
}

export const REVIEW_DEFAULTS: ReviewOptions = { flagAuto: true, includeUndecided: true, includeBackground: false };

export interface Review {
   session_id: string;
   /** The review file on the HPC system; the annotator loads and saves it. */
   path: string;
   system: string;
   created: string;
   options: ReviewOptions;
   counts: { boxes: number; auto_decided: number; needs_review: number };
}

export interface ProtoRCDRecord {
   detect_config: DetectConfig | null;
   detect_job_id: string | null;
   /** Oldest first. */
   embed_jobs: EmbedJob[];
   /** When set, triage uses these instead of the embed jobs' outputs. */
   triage_files: TriageFiles | null;
   triage_session_id: string | null;
   triage_config: (TriageConfig & { inputs?: TriageInputs }) | null;
   /** The last review file written for the annotator, if any. */
   review: Review | null;
   /** The newest self-run script of each stage. */
   scripts: Partial<Record<Stage, StageScript>>;
   script_defaults: { account: string; images: Record<Stage, string> };
   triage_service_configured: boolean;
   proposals_file: string;
}

// ── Triage service messages ───────────────────────────────────────────────────
export interface Proposal {
   proposal_id: number;
   image_id: number;
   file_name: string;
   bbox_xywh: [number, number, number, number];
   score: number;
   crop_url: string | null;
}

export interface DecisionCounts {
   resolve: number;
   clear: number;
   defer: number;
}

export interface RoundSummary {
   round: number;
   acquired: number;
   retired: number;
   counts: DecisionCounts;
   remaining: number;
   cumulative_reviews: number;
}

export interface ValidationSummary {
   checked: number;
   agreed: number;
   accuracy: number | null;
   ci95: [number, number] | null;
   pending_validation_id: string | null;
}

export type SessionStatus = "starting" | "awaiting_labels" | "advancing" | "finished" | "failed" | "restoring";

export interface SessionState {
   session_id: string;
   dataset_id: string;
   status: SessionStatus;
   error: string | null;
   calibrated: boolean;
   rule: Record<string, number | boolean> | null;
   round: number;
   rounds_completed: number;
   /** The round target: the first plan plus every addition. */
   max_rounds: number;
   /** The first round target, then each addition (older sessions may omit it). */
   round_plan?: number[];
   cumulative_reviews: number;
   remaining: number;
   auto_decided: number;
   finish_reason: "max_rounds" | "pool_exhausted" | "failed" | null;
   can_extend: boolean;
   pending_batch: { batch_id: string; phase: "calibration" | "review"; round: number; size: number } | null;
   validation: ValidationSummary;
   labels: Record<string, string> | null;
   config: Omit<TriageConfig, "labels"> & { dataset_id: string };
   rounds: RoundSummary[];
   websocket_path: string;
}

export interface BatchMessage {
   type: "batch";
   batch_id: string;
   phase: "calibration" | "review";
   round: number;
   proposals: Proposal[];
}

export interface ValidationBatchMessage {
   type: "validation_batch";
   validation_id: string;
   proposals: Proposal[];
}

export interface ValidationResultMessage {
   type: "validation_result";
   validation_id: string;
   checked: number;
   agreed: number;
   accuracy: number | null;
   ci95: [number, number] | null;
   by_decision: Record<"resolve" | "clear", { checked: number; agreed: number }>;
   cumulative: ValidationSummary;
}

export interface TriageErrorMessage {
   type: "error";
   code: string;
   message: string;
   request_type: string | null;
}

export type ServerMessage =
   | { type: "state"; state: SessionState }
   | BatchMessage
   | { type: "calibrated"; rule: Record<string, number | boolean>; bank_size: number }
   | { type: "round_result"; result: RoundSummary }
   | { type: "finished"; reason: "max_rounds" | "pool_exhausted"; counts: Record<string, number> }
   | ValidationBatchMessage
   | ValidationResultMessage
   | TriageErrorMessage
   | { type: "pong" };

export interface TriageConnection {
   session_id: string;
   websocket_url: string;
   state: SessionState;
}

// ── Backend calls ─────────────────────────────────────────────────────────────
export interface ApiResult<T> {
   ok: boolean;
   status?: number;
   data?: T;
   /** The server's explanation of a failure, when it gave one. */
   detail?: string;
}

async function request<T>(method: string, url: string, token: string, body?: unknown): Promise<ApiResult<T>> {
   let response: Response;
   try {
      response = await fetch(`${getBaseURL()}${url}`, {
         method,
         headers: { "Tapis-Token": token, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
         body: body !== undefined ? JSON.stringify(body) : undefined,
      });
   } catch (e) {
      return { ok: false, detail: `The server could not be reached (${e instanceof Error ? e.message : e}).` };
   }
   let data: any = null;
   try {
      data = await response.json();
   } catch {
      /* empty or non-JSON body */
   }
   if (!response.ok) {
      const detail = data?.description ?? data?.detail ?? data?.message;
      return { ok: false, status: response.status, detail: typeof detail === "string" ? detail : undefined };
   }
   return { ok: true, status: response.status, data };
}

export const getProtoRCD = (pipeId: string, token: string) =>
   request<ProtoRCDRecord>("GET", `/protorcd/${pipeId}`, token);

export const getTriageReadiness = (pipeId: string, token: string) =>
   request<TriageReadiness>("GET", `/protorcd/${pipeId}/triage/inputs`, token);

export const setTriageFiles = (pipeId: string, files: TriageFiles, token: string) =>
   request<ProtoRCDRecord>("PUT", `/protorcd/${pipeId}/triage/files`, token, files);

export const clearTriageFiles = (pipeId: string, token: string) =>
   request<ProtoRCDRecord>("DELETE", `/protorcd/${pipeId}/triage/files`, token);

export const startTriage = (pipeId: string, config: TriageConfig, token: string) =>
   request<TriageConnection>("POST", `/protorcd/${pipeId}/triage/session`, token, config);

export const getTriage = (pipeId: string, token: string) =>
   request<TriageConnection>("GET", `/protorcd/${pipeId}/triage/session`, token);

export const discardTriage = (pipeId: string, token: string) =>
   request<{ message: string }>("DELETE", `/protorcd/${pipeId}/triage/session`, token);

export const exportTriage = (pipeId: string, token: string, opts: { includeBackground: boolean; save: boolean }) =>
   request<{ saved_path: string | null; coco: unknown }>(
      "GET",
      `/protorcd/${pipeId}/triage/export?include_background=${opts.includeBackground}&save=${opts.save}`,
      token,
   );

export const createScript = (pipeId: string, token: string, stage: Stage, config: object, cluster: ClusterSettings) =>
   request<StageScript>("POST", `/protorcd/${pipeId}/scripts`, token, { stage, config, cluster });

/** Where the cluster downloads a script from (no token needed; the id is the secret). */
export const scriptUrl = (id: string, kind: "sbatch" | "interactive") =>
   `${getBaseURL()}/protorcd/scripts/${id}/${kind}.sh`;

/** Write a review file for the session (or reopen the last one) and point the annotator at it. */
export const openReview = (pipeId: string, token: string, options: ReviewOptions & { rebuild: boolean }) =>
   request<Review>("POST", `/protorcd/${pipeId}/review`, token, options);

/** Join a directory on the HPC system with a COCO file_name relative to it. */
export const joinImagePath = (dir: string, fileName: string) =>
   `${dir.replace(/\/+$/, "")}/${fileName.replace(/^\/+/, "")}`;
