import type {
   Annotation,
   BaseAnnotation,
   Coords,
   EngineContext,
   Insid3Client,
   Insid3Config,
   Insid3Detection,
   Insid3Reference,
   Insid3ReferencePayload,
   SegmentationAnnotation,
} from "./types";

/**
 * Builds an `Insid3Client` that POSTs to `{baseUrl}/predict_reference`. Point it
 * at the Smart Labeler backend's `/insid3` proxy, not at the INSID3 service
 * itself: the service wants an API key that must not reach the browser.
 */
export function createFetchInsid3Client(baseUrl: string, tapisToken: string): Insid3Client {
   const root = baseUrl.replace(/\/+$/, "");
   return {
      async predictReference(payload) {
         const response = await fetch(`${root}/predict_reference`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "Tapis-Token": tapisToken },
            body: JSON.stringify(payload),
         });
         if (!response.ok) {
            const body = await response.json().catch(() => null);
            throw new Error(insid3ErrorText(response.status, body));
         }
         return response.json();
      },
   };
}

/**
 * A readable message for an INSID3 error body. INSID3 sends `message` plus
 * `suggestions` (what to change, e.g. a smaller image size when the GPU runs
 * out of memory); older errors have only `detail`, and validation errors a list.
 */
export function insid3ErrorText(status: number, body: any): string {
   if (body?.message && Array.isArray(body.suggestions) && body.suggestions.length) {
      return `${body.message}\n\nWhat to change:\n${body.suggestions.map((s: string) => `• ${s}`).join("\n")}`;
   }
   const detail = body?.detail;
   if (typeof detail === "string" && detail) return detail;
   if (Array.isArray(detail)) {
      return detail
         .map((d: any) => `${(d?.loc ?? []).filter((x: any) => x !== "body").join(".")}: ${d?.msg ?? JSON.stringify(d)}`)
         .join("\n");
   }
   return detail ? JSON.stringify(detail) : `INSID3 prediction failed (${status})`;
}

const isPolygon = (a: BaseAnnotation): a is SegmentationAnnotation =>
   Array.isArray((a as SegmentationAnnotation).points);

/** `[x1, y1, x2, y2]` around a box or polygon annotation, or null if it has no area. */
export function annotationBox(a: BaseAnnotation): [number, number, number, number] | null {
   let x1: number, y1: number, x2: number, y2: number;
   if (isPolygon(a)) {
      if (a.points.length < 3) return null;
      const xs = a.points.map((p) => p.x);
      const ys = a.points.map((p) => p.y);
      [x1, y1, x2, y2] = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
   } else {
      const b = a as Annotation;
      // A box dragged up or left has a negative width/height.
      [x1, x2] = [Math.min(b.x, b.x + b.width), Math.max(b.x, b.x + b.width)];
      [y1, y2] = [Math.min(b.y, b.y + b.height), Math.max(b.y, b.y + b.height)];
   }
   return x1 < x2 && y1 < y2 ? [x1, y1, x2, y2] : null;
}

/**
 * Groups annotations into one reference entry per label, all drawn on the target
 * image itself (no `image_path`, so INSID3 reuses the target). Polygons go as
 * outlines, boxes as boxes INSID3 turns into masks.
 */
export function annotationsToReferences(annotations: BaseAnnotation[]): Insid3Reference[] {
   const byLabel = new Map<string, Required<Insid3Reference>>();
   for (const a of annotations) {
      const label = (a.label ?? "").trim();
      const box = annotationBox(a);
      if (!label || !box) continue;
      const entry = byLabel.get(label) ?? { label, boxes: [], polygons: [] };
      entry.boxes.push(box);
      entry.polygons.push(isPolygon(a) ? a.points.map((p) => [p.x, p.y]) : null);
      byLabel.set(label, entry);
   }
   // INSID3 wants `polygons` empty or aligned with `boxes`; drop it when all null.
   return [...byLabel.values()].map((e) => (e.polygons.some(Boolean) ? e : { label: e.label, boxes: e.boxes }));
}

/**
 * A drawn exemplar (a detection box or polygon points) as a one-object reference,
 * clamped to the image. Null when nothing with an area is left.
 */
export function exemplarToReference(
   drawn: { x: number; y: number; width: number; height: number } | Coords[],
   label: string,
   imageWidth: number,
   imageHeight: number,
): Insid3Reference | null {
   const clamp = (p: Coords) => ({
      x: Math.min(imageWidth, Math.max(0, p.x)),
      y: Math.min(imageHeight, Math.max(0, p.y)),
   });
   let ann: BaseAnnotation;
   if (Array.isArray(drawn)) {
      ann = { id: "", label, points: drawn.map(clamp) } as SegmentationAnnotation;
   } else {
      const a = clamp({ x: drawn.x, y: drawn.y });
      const b = clamp({ x: drawn.x + drawn.width, y: drawn.y + drawn.height });
      ann = { id: "", label, x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y } as Annotation;
   }
   return annotationsToReferences([ann])[0] ?? null;
}

const iou = (a: number[], b: number[]) => {
   const ix = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
   const iy = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
   const inter = ix * iy;
   const union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter;
   return union > 0 ? inter / union : 0;
};

/**
 * Drops detections that are one of the given objects again. INSID3 finds the
 * references themselves too, and those are already annotated.
 */
export function withoutDuplicates(
   detections: Insid3Detection[],
   existing: BaseAnnotation[],
   threshold = 0.5,
): Insid3Detection[] {
   const boxes = existing.map(annotationBox).filter((b): b is [number, number, number, number] => b !== null);
   return detections.filter((d) => {
      const box = [d.x_min, d.y_min, d.x_max, d.y_max];
      return !boxes.some((b) => iou(b, box) >= threshold);
   });
}

/** The request for INSID3's `/predict_reference`, with the current image as the target. */
export function referencePayload(
   ctx: EngineContext<any>,
   references: Insid3Reference[],
   config: Insid3Config,
): Insid3ReferencePayload {
   const fileName = ctx.fileName ?? "";
   const adv = config.advanced;
   return {
      image_path: fileName,
      image_id: fileName.substring(fileName.lastIndexOf("/") + 1, fileName.lastIndexOf(".")) || "image_0",
      pipe_id: ctx.pipeId || "0",
      system_id: ctx.systemId || "pitzer-tapis",
      references,
      reference_box_masks: adv.referenceBoxMasks,
      min_area: config.minArea,
      is_sahi: config.isSahi,
      ...(config.isSahi && config.tileSize ? { tile_size: config.tileSize } : {}),
      overlap_ratio: adv.overlapRatio,
      nms_iou: adv.nmsIou,
      class_agnostic_nms: adv.classAgnosticNms,
      max_shots: adv.maxShots,
      include_segmentation: true,
      ...(adv.imageSize ? { image_size: adv.imageSize } : {}),
      ...(adv.tau !== undefined ? { tau: adv.tau } : {}),
      ...(adv.mergeThreshold !== undefined ? { merge_threshold: adv.mergeThreshold } : {}),
      ...(adv.maskRefiner ? { mask_refiner: adv.maskRefiner } : {}),
      ...(adv.maskRefiner === "crf" && adv.crfSize ? { crf_size: adv.crfSize } : {}),
   };
}
