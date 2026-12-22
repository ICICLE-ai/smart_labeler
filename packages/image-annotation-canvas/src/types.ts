import type { Dispatch, SetStateAction } from "react";

// ---------------------------------------------------------------------------
// Canvas mode – unified single source of truth shared by every engine.
// Detection and segmentation map their own tools onto this common vocabulary:
//   DRAWING → box-draw (detection) / polygon-place (segmentation)
//   EDIT    → box drag+resize (detection) / vertex drag (segmentation)
// ---------------------------------------------------------------------------
export enum CanvasMode {
   NONE = "NONE",
   DRAWING = "DRAWING",
   EDIT = "EDIT",
   SAM3_CLICK = "SAM3_CLICK",
   SAM3_TEXT = "SAM3_TEXT",
   SAM3_EXEMPLAR = "SAM3_EXEMPLAR",
   /** Drawing an exemplar for INSID3; same interaction as SAM3_EXEMPLAR. */
   INSID3_EXEMPLAR = "INSID3_EXEMPLAR",
}

// ---------------------------------------------------------------------------
// Annotation types
// ---------------------------------------------------------------------------
export interface BaseAnnotation {
   id: string;
   label: string;
   score?: number;
   iou?: number;
   flag?: string;
}

/** Detection bounding box */
export interface Annotation extends BaseAnnotation {
   x: number;
   y: number;
   width: number;
   height: number;
}

/** Segmentation polygon mask */
export interface SegmentationAnnotation extends BaseAnnotation {
   points: { x: number; y: number }[];
}

export interface Coords {
   x: number;
   y: number;
}

export interface Sam3Config {
   patchSize: number;
   detectionConfidence: number;
   maskPrecision: number;
}

/** Shape the user draws to give an exemplar. The service only ever sees its box. */
export type ExemplarShape = "box" | "mask";

/** `[x1, y1, x2, y2]` in whole original-image pixels. */
export type ExemplarBox = [number, number, number, number];

/**
 * Body of `POST /predict_exemplar`. The service rejects unknown fields with a
 * 422, so `patch_size` and `segmentation` from `/predict` must not appear here.
 */
export interface ExemplarPayload {
   image_id: string;
   pipe_id: string;
   system_id: string;
   image_path: string;
   exemplar_box: ExemplarBox;
   threshold: number;
   mask_threshold: number;
}

/**
 * Pluggable prediction backend for SAM3-assisted annotation. Consumers
 * provide either a `sam3Endpoint` (via `createFetchSam3Client`) or a fully
 * custom implementation (e.g. to add retries, auth headers, or route through
 * their own backend proxy).
 */
/** Which tool produced annotations handed to `onAddition`. */
export type AdditionSource =
   | "manual" | "sam3-click" | "sam3-text" | "sam3-exemplar"
   | "insid3-exemplar" | "insid3-annotations";

export interface Sam3Client {
   predict: (payload: Record<string, unknown>, token: string) => Promise<any>;
   /**
    * Finds everything similar to one example box. Optional: the service fetches
    * the image from Tapis, so a client whose images live elsewhere cannot offer
    * it, and the exemplar mode is left out of the SAM3 dialog.
    */
   predictExemplar?: (payload: ExemplarPayload, token: string) => Promise<any>;
}

// ---------------------------------------------------------------------------
// INSID3 – reference-guided segmentation. References are objects on the image
// being annotated; INSID3 finds the others like them on that same image.
// ---------------------------------------------------------------------------

/** One label's reference objects, drawn on the target image itself. */
export interface Insid3Reference {
   label: string;
   /** `[x1, y1, x2, y2]` per object. */
   boxes: number[][];
   /** Outline per box as `[[x, y], ...]`, or null for a plain box. Omit when all null. */
   polygons?: (number[][] | null)[];
}

/** Body of INSID3's `POST /predict_reference`. */
export interface Insid3ReferencePayload {
   image_id: string;
   pipe_id: string;
   system_id: string;
   image_path: string;
   references: Insid3Reference[];
   reference_box_masks: "sam3" | "box";
   min_area: number;
   is_sahi: boolean;
   tile_size?: number;
   include_segmentation: boolean;
}

/** One object in INSID3's SAM3-style response. `confidence` is a 0–1 similarity, not a probability. */
export interface Insid3Detection {
   x_min: number;
   y_min: number;
   x_max: number;
   y_max: number;
   confidence: number;
   label: string;
   segmentation?: number[][];
}

export interface Insid3Client {
   predictReference: (payload: Insid3ReferencePayload) => Promise<{ bboxes?: Insid3Detection[]; warnings?: string[] }>;
}

/**
 * - `exemplar`: draw one box or mask on the image; finds the objects like it.
 * - `annotations`: the objects already annotated on the image are the references.
 */
export type Insid3Mode = "exemplar" | "annotations";

export interface Insid3Config {
   mode: Insid3Mode;
   /** Exemplar: label for the results. Annotations: only use this label (blank = every label). */
   label: string;
   exemplarShape: ExemplarShape;
   minArea: number;
   isSahi: boolean;
   tileSize: number;
}

// ---------------------------------------------------------------------------
// EngineContext – everything the generic shell exposes to an engine.
// `engineState` is an engine-private interaction blob whose shape each engine
// defines via createInitialEngineState().
// ---------------------------------------------------------------------------
export interface EngineContext<T extends BaseAnnotation> {
   // Working annotation set (already filtered by score/label/flag)
   annotations: T[];
   setAnnotations: Dispatch<SetStateAction<T[]>>;
   generatedAnnotations: T[];

   // Engine-private interaction state
   engineState: any;
   setEngineState: Dispatch<SetStateAction<any>>;

   activeMode: CanvasMode;

   // Selection
   selectedId: string | null;
   setSelectedId: Dispatch<SetStateAction<string | null>>;
   selectedIds: string[];
   setSelectedIds: Dispatch<SetStateAction<string[]>>;
   isControlHeld: boolean;

   // Parent callbacks
   onSelection: (id: string | null) => void;
   onMultiSelection?: (ids: string[]) => void;
   onUpdate: (id: string, updates: Partial<T>) => void;
   onAddition?: (annotations: T[], source: AdditionSource) => void;

   // Label dialog – engine stores a "pending" payload and the shell later
   // turns it into an annotation via engine.createFromDialog().
   labelValue: string;
   setLabelValue: (v: string) => void;
   openLabelDialog: (pending: any) => void;

   // SAM3
   sam3Client: Sam3Client;
   tapisToken: string;
   setIsSam3Loading: Dispatch<SetStateAction<boolean>>;
   sam3Config: Sam3Config;
   fileName?: string;
   pipeId?: string;
   systemId?: string;

   // Visual helpers
   setCursor: (cursor: string) => void;
   lineWidth: number;
}

export interface DrawState<T extends BaseAnnotation> {
   annotations: T[];
   generatedAnnotations: T[];
   selectedId: string | null;
   selectedIds: string[];
   engineState: any;
   activeMode: CanvasMode;
   lineWidth: number;
   /** Whether engines should render label badges/text. Boxes/masks always render regardless. */
   showLabels: boolean;
}

// ---------------------------------------------------------------------------
// CanvasEngine – the injected strategy that makes ImageCanvas detection- or
// segmentation-aware.  To add a new annotation kind, implement this interface.
// ---------------------------------------------------------------------------
export interface CanvasEngine<T extends BaseAnnotation> {
   /** Fresh engine-private interaction state (reset on mode change / Escape). */
   createInitialEngineState: () => any;

   onMouseDown?: (coords: Coords, ctx: EngineContext<T>) => void;
   onMouseMove?: (coords: Coords, ctx: EngineContext<T>) => void;
   onMouseUp?: (coords: Coords, ctx: EngineContext<T>) => void;
   onMouseLeave?: (coords: Coords, ctx: EngineContext<T>) => void;

   /** Draw annotations/overlays. The shell has already drawn the base image. */
   draw: (ctx2d: CanvasRenderingContext2D, state: DrawState<T>) => void;

   /** Build a new annotation from the label-dialog payload + entered label. */
   createFromDialog: (pending: any, label: string, annotations: T[]) => T | null;

   /** SAM3 text-prompt prediction (imperative, no mouse event). */
   runSam3Text?: (textPrompts: string[], ctx: EngineContext<T>) => void;

   /** SAM3 exemplar prediction (imperative, no mouse event). */
   runSam3Exemplar?: (box: ExemplarBox, ctx: EngineContext<T>) => void;

   /** Turns INSID3 (or any SAM3-style) detections into this engine's annotations. */
   fromDetections?: (detections: Insid3Detection[], label?: string) => T[];

   /** Enter key while in DRAWING mode (e.g. close a polygon). */
   onDrawingEnterKey?: (ctx: EngineContext<T>) => void;

   /**
    * Centre point of an annotation, in natural image pixels. Lets the shell bring
    * an annotation into view without knowing its shape. Omit it and the canvas
    * simply won't recentre for this annotation kind.
    */
   getCenter?: (annotation: T) => Coords;

   dialogTitle: string;
   labelPlaceholder: string;
}
