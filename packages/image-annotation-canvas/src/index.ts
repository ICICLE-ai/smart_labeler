export { ImageCanvas } from "./ImageCanvas";
export type { ImageCanvasProps } from "./ImageCanvas";

export { detectionEngine } from "./engines/detectionEngine";
export { segmentationEngine } from "./engines/segmentationEngine";

export { createFetchSam3Client, createUploadSam3Client } from "./sam3Client";
export { createFetchInsid3Client } from "./insid3";
export { getLabelColor, LABEL_PALETTE, MAX_SCALE, SAM3_MODES, toExemplarBox } from "./utils";

export { CanvasMode, INSID3_ADVANCED_DEFAULTS } from "./types";
export type {
   BaseAnnotation,
   Annotation,
   SegmentationAnnotation,
   Coords,
   Sam3Config,
   Sam3Client,
   ExemplarBox,
   ExemplarPayload,
   ExemplarShape,
   Insid3Client,
   Insid3Config,
   Insid3Advanced,
   Insid3Mode,
   Insid3Reference,
   Insid3ReferencePayload,
   Insid3Detection,
   AdditionSource,
   EngineContext,
   DrawState,
   CanvasEngine,
} from "./types";
