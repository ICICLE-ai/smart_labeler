import type { RuntimeEnv } from "~/context/AppConfigContext";
import { configureTapisFileExplorer } from "@icicle-ai/tapis-file-explorer";
import { configureImageAnnotator } from "@icicle-ai/image-annotator";
import { configurePatraModelSelector, configureTapisVault } from "@icicle-ai/patra-model-selector";
import { configureVideoSegmentation } from "@icicle-ai/video-segmentation";

// Defaults overridden at runtime by initConfig() (called from root.tsx loader data).
// Never use import.meta.env here — these values must be injectable at container
// start without a Docker rebuild.
let _baseUrl = "http://127.0.0.1:11112";
let _sam3Endpoint = "https://sam3-sailab.nrp-nautilus.io";
let _sam3VideoUrl = "http://127.0.0.1:2129";
let _sam3VideoAuth = "none";
let _tapisBase = "https://icicleai.tapis.io";
let _annotatorType: string | null = null;

export let allowed_systems: { value: string; label: string }[] = [
   { value: "pitzer-tapis", label: "Pitzer (OSC)" },
   { value: "expanse-tapis", label: "Expanse (SDSC)" },
   { value: "ascend-tapis", label: "Ascend (OSC)" },
   { value: "cardinal-tapis", label: "Cardinal (OSC)" },
   { value: "ascend-static", label: "Ascend Authenticated (OSC)" },
   { value: "expanse-tapis-static", label: "Expanse - Authenticated (SDSC)" },
];

// Reassigned by initConfig() from the runtime config (e.g. "local" in Smart Labeler Local).
export let DEFAULT_SYSTEM = "expanse-tapis-static";

let _mode: "local" | "hosted" = "hosted";
let _jobPollMs = 30_000;
let _features: NonNullable<RuntimeEnv["features"]> = {};

export let EMBEDDERS: string[] = [
   "OWLv2 Large Patch14 Ensemble",
   "DINOv3 ViT-S/16 (LVD-1689M Pretrained)",
   "BioCLIP 2 (via pybioclip)",
];

export let PROPOSERS: string[] = [
   "Segment Anything Model 3 (SAM 3)",
   "OWLv2 Large Patch14 Ensemble",
];

export const initConfig = (env: RuntimeEnv) => {
   _baseUrl = env.apiBaseUrl;
   _sam3Endpoint = env.sam3Endpoint;
   _sam3VideoUrl = env.sam3VideoUrl;
   _sam3VideoAuth = (env.sam3VideoAuth ?? "none").toLowerCase();
   if (env.tapisBaseUrl) _tapisBase = env.tapisBaseUrl;
   if (env.allowedSystems) allowed_systems = JSON.parse(env.allowedSystems);
   if (env.embedders) EMBEDDERS = env.embedders.split(",");
   if (env.proposers) PROPOSERS = env.proposers.split(",");
   _annotatorType = env.annotatorType ? env.annotatorType.toUpperCase() : null;
   _mode = env.mode === "local" ? "local" : "hosted";
   if (env.defaultSystem) DEFAULT_SYSTEM = env.defaultSystem;
   if (env.jobPollMs) _jobPollMs = env.jobPollMs;
   _features = env.features ?? {};

   // The @icicle-ai/* packages are deployment-agnostic: they hold the same
   // endpoints in their own module-level config so they can be reused outside
   // this app. Point them at whatever this container was started with.
   configureTapisFileExplorer({
      apiBaseUrl: _baseUrl,
      tapisBaseUrl: _tapisBase,
      allowedSystems: allowed_systems,
      defaultSystem: DEFAULT_SYSTEM,
   });
   configureImageAnnotator({ apiBaseUrl: _baseUrl });
   // Needs the Tapis base URL too: exports can be saved straight onto an HPC system.
   configureVideoSegmentation({
      baseUrl: _sam3VideoUrl,
      tapisBaseUrl: _tapisBase,
      gatewayAuth: _sam3VideoAuth === "gateway",
   });
   // Patra and the Tapis vault are reached through this app's own backend rather
   // than directly: a direct browser call is cross-origin and neither upstream
   // sends CORS headers for it.
   configurePatraModelSelector({ proxy: { baseUrl: _baseUrl } });
   configureTapisVault({ proxy: { baseUrl: _baseUrl } });
};

/**
 * True when this page is running inside an iframe.
 *
 * Accessing `window.top` across origins throws, which is itself the answer:
 * a cross-origin parent means we are embedded (e.g. the Tapis portal).
 */
export const isEmbedded = (): boolean => {
   if (typeof window === "undefined") return false;
   try {
      return window.self !== window.top;
   } catch {
      return true;
   }
};

/**
 * Whether the browser will let this page use cookies/storage here. In a
 * cross-site iframe, third-party cookie restrictions mean the Tapis session
 * cookie this app depends on is often unavailable — which looks like being
 * silently signed out rather than an error.
 */
export const storageAvailable = (): boolean => {
   try {
      window.localStorage.setItem("__probe__", "1");
      window.localStorage.removeItem("__probe__");
      return true;
   } catch {
      return false;
   }
};

export const getBaseURL = () => _baseUrl;
export const getSam3Endpoint = () => _sam3Endpoint;
export const getSam3VideoUrl = () => _sam3VideoUrl;
export const getSam3VideoAuth = () => _sam3VideoAuth;
export const getTapisBaseURL = () => _tapisBase;
export const getAnnotatorType = () => _annotatorType;
/**
 * Smart Labeler Local: re-read the systems (this computer and the SSH profiles) after
 * profiles change, so pickers opened from now on list them without a reload.
 */
export const refreshSystems = async (token: string) => {
   if (_mode !== "local") return;
   const res = await fetch(`${_baseUrl}/local/systems`, { headers: { "Tapis-Token": token } });
   if (!res.ok) return;
   allowed_systems = (await res.json()).map((s: { value: string; label: string }) => ({ value: s.value, label: s.label }));
   configureTapisFileExplorer({ allowedSystems: allowed_systems });
};

/** True in Smart Labeler Local: no Tapis, files and jobs on this computer or SSH clusters. */
export const isLocalMode = () => _mode === "local";
export const getJobPollMs = () => _jobPollMs;
/** Whether an optional part of the app is on (everything is, unless the config turns it off). */
export const hasFeature = (name: keyof NonNullable<RuntimeEnv["features"]>) => _features[name] !== false;

// Full application title per annotator type. Falls back to the bare product
// name when the type is unset (show-all mode) or unrecognised.
export const APP_TITLES: Record<string, string> = {
   DETECTION: "Smart Labeling Service for Object Detection",
   PROTORCD: "Smart Labeler",
   SEGMENTATION: "Intelligent Semantic Segmentation & Annotation",
   VIDEO_SEGMENTATION: "Video Segmentation & Tracking",
};

export const getAppTitle = (annotatorType?: string | null): string =>
   (annotatorType && APP_TITLES[annotatorType.toUpperCase()]) || "Smart Labeler";

// Strips PowerPoint/rich-text artefacts that silently break URL encoding.
export const sanitizePath = (path: string): string =>
   path
      .trim()
      .replace(
         /[\u00A0\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200A\u202F\u205F\u3000]/g,
         " ",
      )
      .replace(/[\u200B\u200C\u200D\uFEFF\u200E\u200F\u2028\u2029]/g, "")
      .replace(/[\r\n\t]+/g, "");

/**
 * Statuses worth trying again. A cold backend answers 502/503 for the first
 * request or two; 401/403/404 are definite answers and retrying only delays
 * the real error.
 */
const TRANSIENT_STATUSES = new Set([408, 425, 429, 500, 502, 503, 504]);
const RETRY_DELAYS_MS = [400, 1200];

/**
 * GET returning parsed JSON, or null.
 *
 * Retries transient failures. The dashboard's pipeline list used to go straight
 * to "Failed to load pipelines" whenever the backend was still warming up, so
 * the first one or two visits after an idle period always looked broken and the
 * user had to reload.
 */
export const fetchAndReturnData = async (
   url: string,
   token: string | null,
   opts?: {
      /**
       * Receives the HTTP status of the final attempt, or null when the request
       * never reached the server.
       *
       * Without this the caller only ever sees `null` and cannot tell an expired
       * session from a backend that is down — so an expired token was reported
       * as a network problem, sending people to check the wrong thing.
       */
      onStatus?: (status: number | null) => void;
   },
): Promise<any> => {
   for (let attempt = 0; ; attempt++) {
      let response: Response | null = null;
      try {
         response = await fetch(`${_baseUrl}${url}`, {
            headers: { "Tapis-Token": token ?? "" },
         });
      } catch {
         response = null;   // network-level failure; treated as transient
      }

      if (response?.ok) { opts?.onStatus?.(response.status); return response.json(); }

      const retriable = response === null || TRANSIENT_STATUSES.has(response.status);
      if (!retriable || attempt >= RETRY_DELAYS_MS.length) {
         if (response && !response.ok) console.warn(`GET ${url} failed with ${response.status}`);
         opts?.onStatus?.(response?.status ?? null);
         return null;
      }
      await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attempt]));
   }
};

export function getC(cookiesH: string | null | undefined) {
   if (!cookiesH || typeof cookiesH !== "string") {
      return null;
   }

   const cookies = cookiesH.split(";");
   for (const cookie of cookies) {
      const eqIdx = cookie.indexOf("=");
      if (eqIdx === -1) continue;
      const cookieName = cookie.slice(0, eqIdx).trim();
      const cookieValue = cookie.slice(eqIdx + 1).trim();
      if (cookieName === "X-Tapis-Token") {
         console.log(cookieName);
         let jwt = decodeURIComponent(cookieValue);
         return jwt;
      } else if (cookieName === "token") {
         return decodeURIComponent(cookieValue);
      } else if (cookieName === "tapis-token") {
         console.log(cookieName);
         let jwt = JSON.parse(decodeURIComponent(cookieValue))["access_token"];
         return jwt;
      }
   }
   return null;
}

export const saveFile = async (
   url: string,
   content: string,
   token: string,
): Promise<boolean> => {
   const response = await fetch(`${_baseUrl}${url}`, {
      method: "POST",
      headers: {
         "Tapis-Token": token,
         "Content-Type": "application/json",
      },
      body: content,
   });
   return response.ok;
};

export const SubmitData = async (
   url: string,
   data: unknown,
   token: string,
   method: "POST" | "PATCH" | "PUT" = "POST",
): Promise<any> => {
   const response = await fetch(`${_baseUrl}${url}`, {
      method,
      headers: {
         "Tapis-Token": token,
         "Content-Type": "application/json",
      },
      body: JSON.stringify(data),
   });
   if (!response.ok) return null;
   return response.json();
};

/** One readable sentence for a refused job submission. */
export const describeJobFailure = (what: string, res: { status?: number; detail?: string }): string => {
   const parts = [`${what} was NOT submitted.`];
   if (res.detail) parts.push(res.detail);
   else if (res.status) parts.push(`The server answered with error ${res.status}.`);
   else parts.push("The server could not be reached.");
   return parts.join("\n\n");
};

export interface JobSubmitResult {
   ok: boolean;
   status?: number;
   /** Server's explanation, when it gave one. */
   detail?: string;
   /** The Tapis job id, present only on a confirmed submission. */
   uuid?: string;
}

/**
 * POST that submits a job and reports truthfully whether it was accepted.
 *
 * `SubmitData` resolves to the parsed body and only returns null when the HTTP
 * status is bad, so a 200 carrying {"status": "error"} read as success and the
 * UI announced jobs that were never queued. This treats anything without a job
 * id as a failure and keeps the reason, so the caller can show it.
 */
export const SubmitJob = async (
   url: string,
   data: unknown,
   token: string,
): Promise<JobSubmitResult> => {
   let response: Response;
   try {
      response = await fetch(`${_baseUrl}${url}`, {
         method: "POST",
         headers: {
            "Tapis-Token": token,
            "Content-Type": "application/json",
         },
         body: JSON.stringify(data),
      });
   } catch (e) {
      return { ok: false, detail: e instanceof Error ? e.message : String(e) };
   }

   const text = await response.text().catch(() => "");
   let body: any = null;
   try {
      body = text ? JSON.parse(text) : null;
   } catch {
      /* not JSON — fall back to the raw text below */
   }

   const picked = body?.description ?? body?.message ?? body?.detail ?? body?.error;
   // A non-JSON body is usually a proxy's or framework's HTML error page. Its
   // markup says nothing to a user, so fall back to the status code instead.
   const looksLikeMarkup = /^\s*<(!doctype|html|head|body|title)/i.test(text);
   const detail = typeof picked === "string" && picked.trim()
      ? picked.trim()
      : (text && !body && !looksLikeMarkup ? text.slice(0, 500) : undefined);

   if (!response.ok) return { ok: false, status: response.status, detail };

   // A 2xx still has to carry a job id. An older server reports a failed
   // submission as 200 with status:"error", and that must not read as success.
   const uuid = typeof body?.uuid === "string" ? body.uuid : undefined;
   if (body?.status === "error" || !uuid) {
      return {
         ok: false,
         status: response.status,
         detail: detail ?? "The server did not return a job id, so the job was not queued.",
      };
   }
   return { ok: true, status: response.status, uuid };
};

export interface DeleteResult {
   ok: boolean;
   status?: number;
   /** Server's explanation, when it gave one. */
   detail?: string;
}

/**
 * DELETE that reports whether it worked. It used to return null on failure,
 * which every caller treated the same as a successful empty body — so a refused
 * delete looked exactly like a successful one.
 */
export const DeleteData = async (url: string, token: string): Promise<DeleteResult> => {
   let response: Response;
   try {
      response = await fetch(`${_baseUrl}${url}`, {
         method: "DELETE",
         headers: {
            "Tapis-Token": token,
            "Content-Type": "application/json",
         },
      });
   } catch (e) {
      return { ok: false, detail: e instanceof Error ? e.message : String(e) };
   }
   if (response.ok) return { ok: true, status: response.status };

   let detail: string | undefined;
   try {
      const text = await response.text();
      try {
         const body = JSON.parse(text);
         const picked = body?.description ?? body?.message ?? body?.detail ?? body?.error;
         detail = typeof picked === "string" ? picked : undefined;
      } catch {
         detail = text || undefined;
      }
   } catch {
      /* no body */
   }
   return { ok: false, status: response.status, detail };
};

export const SubmitFile = async (
   url: string,
   file: File,
   token: string,
): Promise<any> => {
   const formData = new FormData();
   formData.append("file", file);
   const response = await fetch(`${_baseUrl}${url}`, {
      method: "POST",
      headers: {
         "Tapis-Token": token,
      },
      body: formData,
   });
   if (!response.ok) return null;
   return response.json();
};

// Encode a file-system path for use in a Tapis URL: strip the leading slash and
// percent-encode each segment individually so path separators stay intact.
const encodeTapisPath = (path: string): string =>
   path.replace(/^\/+/, "").split("/").map(encodeURIComponent).join("/");

const TAPIS_IMAGE_EXTS = new Set([
   ".jpeg",
   ".jpg",
   ".png",
   ".tif",
   ".tiff",
   ".gif",
   ".bmp",
   ".webp",
]);

export const getImage = async (
   path: string,
   pipeId: string,
   system: string,
   cookie: any,
   signal?: AbortSignal,
): Promise<string> =>
   getImageWithToken(path, pipeId, system, cookie["tapis-token"]?.["access_token"] ?? "", signal);

// Takes the token itself. Callers that already hold it use this rather than
// wrapping it in a cookie-shaped object: client/Dockerfile rewrites the cookie
// lookup above to ["X-Tapis-Token"] at build time, which such an object misses.
export const getImageWithToken = async (
   path: string,
   pipeId: string,
   system: string,
   token: string,
   signal?: AbortSignal,
): Promise<string> => {
   const lower = path.toLowerCase();
   const isTiff = lower.endsWith(".tif") || lower.endsWith(".tiff");

   if (isTiff) {
      // TIFF files must go through the backend for OpenCV → JPEG conversion.
      const encodedPath = encodeURIComponent(path);
      const response = await fetch(
         `${_baseUrl}/get-img/${pipeId}/${system}?filePath=${encodedPath}`,
         { headers: { "Tapis-Token": token }, signal },
      );
      const blob = await response.blob();
      return URL.createObjectURL(blob);
   }

   // All other formats: call Tapis directly (CORS is open on icicleai.tapis.io).
   const url = `${_tapisBase}/v3/files/content/${system}/${encodeTapisPath(
      path,
   )}`;
   const response = await fetch(url, {
      headers: { "X-Tapis-Token": token },
      signal,
   });
   if (!response.ok)
      throw new Error(`Tapis image fetch failed: ${response.status}`);
   const blob = await response.blob();
   return URL.createObjectURL(blob);
};

// List subdirectories and image files at a Tapis path directly from the browser.
// Returns the same shape as the backend /get-dir-contents endpoint.
export const getDirContentsFromTapis = async (
   dirPath: string,
   system: string,
   token: string,
): Promise<{ dirs: Array<{ name: string; path: string }>; imgs: string[] }> => {
   const url = `${_tapisBase}/v3/files/ops/${system}/${encodeTapisPath(
      dirPath,
   )}?offset=0&limit=1000`;
   const response = await fetch(url, { headers: { "X-Tapis-Token": token } });
   if (!response.ok) return { dirs: [], imgs: [] };
   const results: Array<{ name: string; path: string; type: string }> =
      (await response.json()).result ?? [];
   const cleanDir = dirPath.replace(/^\/+/, "").replace(/\/+$/, "");
   const dirs: Array<{ name: string; path: string }> = [];
   const imgs: string[] = [];
   for (const item of results) {
      if (
         item.type === "dir" &&
         item.path.replace(/^\/+/, "").replace(/\/+$/, "") !== cleanDir
      ) {
         dirs.push({ name: item.name, path: item.path });
      } else if (item.type === "file") {
         const ext = `.${item.name.toLowerCase().split(".").pop() ?? ""}`;
         if (TAPIS_IMAGE_EXTS.has(ext)) imgs.push(item.path);
      }
   }
   return { dirs, imgs };
};

// Generic Tapis directory listing: returns ALL subdirectories and files at a
// path (not filtered to images). Backs the file/dir selection modal. Uses the
// same direct-to-Tapis + X-Tapis-Token pattern as getDirContentsFromTapis, so
// it authenticates identically to the rest of the app's client-side calls.
export const getTapisDirListing = async (
   dirPath: string,
   system: string,
   token: string,
): Promise<{
   dirs: Array<{ name: string; path: string }>;
   files: Array<{ name: string; path: string }>;
}> => {
   const url = `${_tapisBase}/v3/files/ops/${system}/${encodeTapisPath(
      dirPath,
   )}?offset=0&limit=1000`;
   const response = await fetch(url, { headers: { "X-Tapis-Token": token } });
   if (!response.ok)
      throw new Error(`Tapis listing failed: ${response.status}`);
   const results: Array<{ name: string; path: string; type: string }> =
      (await response.json()).result ?? [];
   const cleanDir = dirPath.replace(/^\/+/, "").replace(/\/+$/, "");
   const dirs: Array<{ name: string; path: string }> = [];
   const files: Array<{ name: string; path: string }> = [];
   for (const item of results) {
      const norm = item.path.replace(/^\/+/, "").replace(/\/+$/, "");
      // Tapis lists the queried directory itself as an entry — skip it.
      if (item.type === "dir" && norm !== cleanDir) {
         dirs.push({ name: item.name, path: item.path });
      } else if (item.type === "file") {
         files.push({ name: item.name, path: item.path });
      }
   }
   return { dirs, files };
};

export const getImages = async (
   paths: string[],
   pipeId: string,
   system: string,
   cookie: any,
   signal?: AbortSignal,
): Promise<Map<string, string>> => {
   const urlMap = new Map<string, string>();
   await Promise.all(
      paths.map(async (path) => {
         try {
            const url = await getImage(path, pipeId, system, cookie, signal);
            urlMap.set(path, url);
         } catch (e) {
            if (e instanceof Error && e.name === "AbortError") return;
            console.error(`Failed to fetch image ${path}:`, e);
         }
      }),
   );
   return urlMap;
};

export const fetchFile = async (
   url: string,
   token: string,
): Promise<Response> => {
   return fetch(`${_baseUrl}${url}`, {
      headers: { "Tapis-Token": token },
   });
};

// fetchFile with automatic retry + exponential backoff. The backend /get_file
export const fetchFileWithRetry = async (
   url: string,
   token: string,
   attempts: number = 3,
   initialDelayMs: number = 1000,
): Promise<Response> => {
   let lastError: unknown;
   for (let i = 0; i < attempts; i++) {
      try {
         const res = await fetchFile(url, token);
         if (res.ok) return res;
         lastError = new Error(`HTTP ${res.status}`);
      } catch (e) {
         lastError = e; // network-level failure
      }
      if (i < attempts - 1)
         await new Promise((r) => setTimeout(r, initialDelayMs * 2 ** i));
   }
   throw lastError instanceof Error ? lastError : new Error(String(lastError));
};

export const getFile = async (
   url: string,
   pipeId: string,
   system: string,
   cookie: any,
): Promise<Response> => {
   const token = cookie["tapis-token"]?.["access_token"] ?? "";
   return fetchFile(
      `/get_file/${pipeId}/${system}?filePath=${encodeURIComponent(url)}`,
      token,
   );
};

export const sam3Predictions = async (
   payload: object,
   token: string,
): Promise<any> => {
   const response = await fetch(`${_sam3Endpoint}/predict`, {
      method: "POST",
      headers: {
         "Content-Type": "application/json",
         token: token,
      },
      body: JSON.stringify(payload),
   });
   if (!response.ok) throw new Error("SAM3 prediction failed");
   return response.json();
};

export enum TYPE {
   DETECTION = "DETECTION",
   /** Detection by ProtoRCD: proposal + embedding jobs, then human-in-the-loop triage. */
   PROTORCD = "PROTORCD",
   CLASSIFICATION = "CLASSIFICATION",
   SEGMENTATION = "SEGMENTATION",
   VIDEO_SEGMENTATION = "VIDEO_SEGMENTATION",
}

/** Pipeline types that belong to object detection (listed and created together). */
export const DETECTION_TYPES: string[] = [TYPE.DETECTION, TYPE.PROTORCD];
export const isDetectionType = (type?: string | null): boolean =>
   !!type && DETECTION_TYPES.includes(type);

export enum JobStatus {
   PENDING = "PENDING",
   PROCESSING_INPUTS = "PROCESSING_INPUTS",
   STAGING_INPUTS = "STAGING_INPUTS",
   STAGING_JOB = "STAGING_JOB",
   SUBMITTING_JOB = "SUBMITTING_JOB",
   QUEUED = "QUEUED",
   RUNNING = "RUNNING",
   ARCHIVING = "ARCHIVING",
   BLOCKED = "BLOCKED",
   PAUSED = "PAUSED",
   FINISHED = "FINISHED",
   CANCELLED = "CANCELLED",
   FAILED = "FAILED",
}

export const JobStatusDescriptions: Record<JobStatus, string> = {
   [JobStatus.PENDING]: "Job processing beginning",
   [JobStatus.PROCESSING_INPUTS]: "Identifying input files for staging",
   [JobStatus.STAGING_INPUTS]:
      "Transferring job input data to execution system",
   [JobStatus.STAGING_JOB]: "Staging runtime assets to execution system",
   [JobStatus.SUBMITTING_JOB]: "Submitting job to execution system",
   [JobStatus.QUEUED]:
      "Job queued to execution system queue (when jobType is BATCH)",
   [JobStatus.RUNNING]: "Job running on execution system",
   [JobStatus.ARCHIVING]: "Transferring job output to archive system",
   [JobStatus.BLOCKED]: "Job blocked",
   [JobStatus.PAUSED]: "Job processing suspended",
   [JobStatus.FINISHED]: "Job completed successfully",
   [JobStatus.CANCELLED]: "Job execution cancelled",
   [JobStatus.FAILED]: "Job failed",
};
