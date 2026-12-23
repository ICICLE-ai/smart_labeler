import {
   Box,
   Button,
   Dialog,
   DialogActions,
   DialogContent,
   DialogTitle,
   Paper,
   TextField,
} from "@mui/material";
import { TransformComponent, TransformWrapper, type ReactZoomPanPinchRef } from "react-zoom-pan-pinch";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Controls from "./Controls";
import { MAX_SCALE, SAM3_MODES, toExemplarBox } from "./utils";
import { createFetchSam3Client } from "./sam3Client";
import { annotationsToReferences, exemplarToReference, referencePayload, withoutDuplicates } from "./insid3";
import { detectionEngine } from "./engines/detectionEngine";
import { segmentationEngine } from "./engines/segmentationEngine";
import {
   CanvasMode,
   type BaseAnnotation,
   type AdditionSource,
   type CanvasEngine,
   type EngineContext,
   type ExemplarShape,
   type Insid3Client,
   type Insid3Config,
   type Insid3Reference,
   type Sam3Client,
   type Sam3Config,
} from "./types";

// Re-exports for convenience so most consumers only need one import path.
export { CanvasMode } from "./types";
export type { Annotation, SegmentationAnnotation, BaseAnnotation, CanvasEngine, Sam3Client } from "./types";
export { detectionEngine } from "./engines/detectionEngine";
export { segmentationEngine } from "./engines/segmentationEngine";

// Wheel zoom increment. react-zoom-pan-pinch only consults this when its `smooth`
// option is off; by default it scales by `smoothStep * |deltaY|` instead, so this
// value is currently unused. It is kept at a sane magnitude regardless — the
// previous 100 would have jumped straight from minScale to maxScale on a single
// wheel notch the moment anything turned `smooth` off.
const SCROLL_STEP = 0.2;

/** How long the pan takes when recentring on an annotation, in ms. */
const CENTER_ANIMATION_MS = 250;

interface ImageCanvasProps<T extends BaseAnnotation> {
   /** Strategy that makes the canvas detection- or segmentation-aware. */
   engine: CanvasEngine<T>;
   fileName?: string;
   systemId?: string;
   pipeId?: string;
   file: any | null;
   annotations: T[] | [];
   generatedAnnotations?: T[] | [];
   isEditable?: boolean;
   /**
    * Called with annotations the user just created. `source` says which tool made
    * them — a text prompt can return many unrelated regions, a click refines one.
    */
   onAddition?: (annotations: T[], source: AdditionSource) => void;
   selectedAnnotationId: string | null;
   selectedAnnotationIds?: string[];
   onSelection: (id: string | null) => void;
   onMultiSelection?: (ids: string[]) => void;
   onUpdate: (id: string, updates: Partial<T>) => void;
   deleteAnnotations?: (ids: string[]) => void;
   setFileSize: (size: { width: number; height: number }) => void;
   isGraphMode?: boolean;
   handleRenderGraph?: () => void;
   graph?: React.ReactElement | null;
   isGraphEnabled: boolean;
   score: number;
   activeLabels?: string[];
   activeFlags?: string[];
   onImageLoaded?: () => void;
   /** Bearer/auth token forwarded to the SAM3 prediction request. */
   tapisToken?: string;
   /** Base URL of a SAM3-compatible `/predict` endpoint. Ignored if `sam3Client` is provided. */
   sam3Endpoint?: string;
   /** Custom SAM3 prediction backend. Overrides `sam3Endpoint` when provided. */
   sam3Client?: Sam3Client;
   /**
    * INSID3 backend (see `createFetchInsid3Client`). When given, the AI-assisted
    * annotation dialog offers INSID3 next to SAM3, run on this same image.
    */
   insid3Client?: Insid3Client;
   /**
    * Label pre-selected by the consumer for anything drawn from now on. When set,
    * new annotations take it immediately and the "New annotation" label prompt is
    * skipped — draw a box and it is already labelled. Leave unset (or blank) to
    * keep prompting for a label per annotation.
    */
   defaultLabel?: string;
   /**
    * Asks the canvas to bring one annotation into the middle of the view, without
    * changing the zoom level. `nonce` is what triggers it, so selecting the same
    * annotation again after panning away recentres it; pass a new nonce each time.
    * Meant for selections made outside the canvas (e.g. an annotation list) —
    * recentring on a selection the user made *on* the canvas would yank the view
    * out from under them.
    */
   focusRequest?: { id: string; nonce: number } | null;
}

function ImageCanvasInner<T extends BaseAnnotation>(props: ImageCanvasProps<T>) {
   const { engine } = props;

   // ---------------------------------------------------------------------------
   // Refs
   // ---------------------------------------------------------------------------
   const transformContainerRef = useRef(null);
   const parentRef = useRef<HTMLDivElement>(null);
   const canvasRef = useRef<HTMLCanvasElement>(null);
   const isControlHeld = useRef<boolean>(false);

   // ---------------------------------------------------------------------------
   // State
   // ---------------------------------------------------------------------------
   const [activeMode, setActiveMode] = useState<CanvasMode>(CanvasMode.NONE);
   const [annotations, setAnnotations] = useState<T[]>(props.annotations);
   const [generatedAnnotations, setGeneratedAnnotations] = useState<T[]>(props.generatedAnnotations || []);
   const [engineState, setEngineState] = useState<any>(() => engine.createInitialEngineState());

   const [naturalHeight, setNaturalHeight] = useState<number>(1);
   const [naturalWidth, setNaturalWidth] = useState<number>(1);
   const [image, setImage] = useState<HTMLImageElement | null>(null);
   const [displayImage, setDisplayImage] = useState<boolean | null>(true);
   const [file, setFile] = useState<any | null>(props.file);

   const [labelDialogOpen, setLabelDialogOpen] = useState<boolean>(false);
   const [pendingAnnotation, setPendingAnnotation] = useState<any>(null);
   const [labelValue, setLabelValue] = useState<string>("");

   const [selectedId, setSelectedId] = useState<string | null>(props.selectedAnnotationId);
   const [selectedIds, setSelectedIds] = useState<string[]>(props.selectedAnnotationIds ?? []);

   const [editable] = useState<boolean>(props.isEditable || false);
   const [graphEnabled, setGraphEnabled] = useState<boolean>(props.isGraphMode || false);
   const [sam3Config, setSam3Config] = useState<Sam3Config>({ patchSize: 0, detectionConfidence: 0.3, maskPrecision: 0.3 });
   const [isSam3Loading, setIsSam3Loading] = useState<boolean>(false);
   // The exemplar is drawn with whichever engine owns the chosen shape, so a box can
   // prompt a segmentation canvas and a mask a detection one. It gets its own state
   // and never touches the annotations.
   const [exemplarEngine, setExemplarEngine] = useState<CanvasEngine<any>>(detectionEngine);
   const [exemplarEngineState, setExemplarEngineState] = useState<any>(() => detectionEngine.createInitialEngineState());
   const [pendingExemplar, setPendingExemplar] = useState<any>(null);
   const [insid3Config, setInsid3Config] = useState<Insid3Config | null>(null);
   const [lineWidth, setLineWidth] = useState<number>(8);
   // Label badges/text default to hidden — only boxes/masks render until the user opts in.
   const [showLabels, setShowLabels] = useState<boolean>(false);

   const sam3Client = useMemo<Sam3Client>(
      () => props.sam3Client ?? createFetchSam3Client(props.sam3Endpoint ?? ""),
      [props.sam3Client, props.sam3Endpoint]
   );

   const isCanvasActive = activeMode !== CanvasMode.NONE;
   const isExemplarMode = activeMode === CanvasMode.SAM3_EXEMPLAR || activeMode === CanvasMode.INSID3_EXEMPLAR;

   // ---------------------------------------------------------------------------
   // Effects – image loading, prop sync, filtering
   // ---------------------------------------------------------------------------
   useEffect(() => {
      if (props.file) {
         setFile(props.file);
         setDisplayImage(true);
         const img = new Image();
         img.src = props.file;
         img.onload = () => {
            setImage(img);
            setNaturalHeight(img.naturalHeight);
            setNaturalWidth(img.naturalWidth);
            props.onImageLoaded?.();
         };
         img.onerror = (e) => console.error("Failed to load image.", e);
      }
   }, [props.file]);

   // An exemplar belongs to the image it was drawn on.
   useEffect(() => {
      setPendingExemplar(null);
      setExemplarEngineState(exemplarEngine.createInitialEngineState());
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [props.file, props.fileName]);

   useEffect(() => { setSelectedId(props.selectedAnnotationId); }, [props.selectedAnnotationId]);
   useEffect(() => { setSelectedIds(props.selectedAnnotationIds ?? []); }, [props.selectedAnnotationIds]);
   useEffect(() => { setGeneratedAnnotations(props.generatedAnnotations || []); }, [props.generatedAnnotations]);

   // Filter visible annotations when score/label/flag filters change
   useEffect(() => {
      setAnnotations(
         props.annotations.filter((ann) => {
            const passScore = ann.score === undefined || (props.score !== undefined && ann.score >= props.score);
            const passLabel = !props.activeLabels?.length || props.activeLabels.includes(ann.label);
            const passFlag = !props.activeFlags?.length || props.activeFlags.some((f) => ann.flag?.includes(f));
            return passScore && passLabel && passFlag;
         })
      );
   }, [props.score, props.activeLabels, props.activeFlags, props.annotations]);

   useEffect(() => {
      const handleResize = () => {
         if (file) {
            const img = new Image();
            img.src = file;
            img.onload = () => {
               setImage(img);
               setNaturalHeight(img.naturalHeight);
               setNaturalWidth(img.naturalWidth);
            };
         }
      };
      window.addEventListener("resize", handleResize);
      return () => window.removeEventListener("resize", handleResize);
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [window.innerWidth, window.innerHeight]);

   useEffect(() => { props.setFileSize({ width: naturalWidth, height: naturalHeight }); }, [naturalHeight, naturalWidth]);

   // Keyboard: Delete/Backspace removes selection; Escape resets; Enter → engine hook (e.g. close polygon)
   useEffect(() => {
      const onKey = (e: KeyboardEvent) => {
         const active = document.activeElement;
         if (active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement || (active as HTMLElement)?.isContentEditable) return;

         if (e.key === "Delete" || e.key === "Backspace") {
            const toDelete = selectedIds.length > 0 ? selectedIds : selectedId ? [selectedId] : [];
            if (!toDelete.length) return;
            setAnnotations((prev) => prev.filter((a) => !toDelete.includes(a.id)));
            props.deleteAnnotations?.(toDelete);
            setSelectedIds([]);
            setSelectedId(null);
            props.onMultiSelection?.([]);
            props.onSelection(null);
         } else if (e.key === "Escape") {
            setActiveMode(CanvasMode.NONE);
            setSelectedIds([]);
            setSelectedId(null);
            setEngineState(engine.createInitialEngineState());
            setLabelDialogOpen(false);
            setPendingAnnotation(null);
            setLabelValue("");
            setIsSam3Loading(false);
            props.onMultiSelection?.([]);
            props.onSelection(null);
            // Notify Controls to reset all tools
            window.dispatchEvent(new Event("canvas-escape-pressed"));
         } else if (e.key === "Enter" && activeMode === CanvasMode.DRAWING) {
            engine.onDrawingEnterKey?.(buildContext());
         } else if (e.key === "Enter" && isExemplarMode) {
            exemplarEngine.onDrawingEnterKey?.(buildExemplarContext());
         }
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [selectedIds, selectedId, activeMode, engineState, annotations, exemplarEngine, exemplarEngineState]);

   // Track Control / Command key for multi-select
   useEffect(() => {
      const onDown = (e: KeyboardEvent) => { if (e.key === "Control" || e.key === "Meta") isControlHeld.current = true; };
      const onUp = (e: KeyboardEvent) => { if (e.key === "Control" || e.key === "Meta") isControlHeld.current = false; };
      window.addEventListener("keydown", onDown);
      window.addEventListener("keyup", onUp);
      return () => { window.removeEventListener("keydown", onDown); window.removeEventListener("keyup", onUp); };
   }, []);

   useEffect(() => {
      if (!graphEnabled) {
         draw();
      } else {
         props.handleRenderGraph?.();
         if (transformContainerRef.current) {
            const instance = (transformContainerRef.current as any).instance;
            if (instance && typeof instance.resetTransform === "function") instance.resetTransform();
         }
      }
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [graphEnabled]);

   // ---------------------------------------------------------------------------
   // Helpers
   // ---------------------------------------------------------------------------
   const getCanvasCoordinates = (event: React.MouseEvent<HTMLCanvasElement>) => {
      const canvas = canvasRef.current;
      if (!canvas) return { x: 0, y: 0 };
      const rect = canvas.getBoundingClientRect();
      // rect reflects post-CSS-transform size (incl. zoom-pan-pinch scale);
      // canvas.width/height = natural image size, so this maps screen → natural px.
      const scaleX = canvas.width / rect.width;
      const scaleY = canvas.height / rect.height;
      return { x: (event.clientX - rect.left) * scaleX, y: (event.clientY - rect.top) * scaleY };
   };

   // `defaultLabel` is read through a ref so the engine's mouse handlers — which
   // capture a context built earlier in the same gesture — always see the label
   // that is selected right now.
   const defaultLabelRef = useRef<string>(props.defaultLabel ?? "");
   defaultLabelRef.current = props.defaultLabel ?? "";

   const openLabelDialog = (pending: any) => {
      // A pre-selected label means the user has already answered the question the
      // dialog would ask: create the annotation straight away.
      const preset = defaultLabelRef.current.trim();
      if (preset) {
         const created = engine.createFromDialog(pending, preset, annotations);
         if (created) {
            setAnnotations((prev) => [...prev, created]);
            props.onAddition?.([created], "manual");
         }
         return;
      }
      setPendingAnnotation(pending);
      setLabelValue("");
      setLabelDialogOpen(true);
   };

   const setCursor = (cursor: string) => { if (canvasRef.current) canvasRef.current.style.cursor = cursor; };

   const buildContext = (overrides?: Partial<EngineContext<T>>): EngineContext<T> => ({
      annotations,
      setAnnotations,
      generatedAnnotations,
      engineState,
      setEngineState,
      activeMode,
      selectedId,
      setSelectedId,
      selectedIds,
      setSelectedIds,
      isControlHeld: isControlHeld.current,
      onSelection: props.onSelection,
      onMultiSelection: props.onMultiSelection,
      onUpdate: props.onUpdate,
      onAddition: props.onAddition,
      labelValue,
      setLabelValue,
      openLabelDialog,
      sam3Client,
      tapisToken: props.tapisToken ?? "",
      setIsSam3Loading,
      sam3Config,
      fileName: props.fileName,
      pipeId: props.pipeId,
      systemId: props.systemId,
      setCursor,
      lineWidth,
      ...overrides,
   });

   // What the exemplar's engine sees: an empty canvas in drawing mode, so clicks
   // that land on an existing annotation still draw instead of selecting it, and a
   // finished shape becomes the pending exemplar rather than a new annotation.
   const buildExemplarContext = (): EngineContext<any> => ({
      ...buildContext(),
      annotations: [],
      generatedAnnotations: [],
      engineState: exemplarEngineState,
      setEngineState: setExemplarEngineState,
      activeMode: CanvasMode.DRAWING,
      selectedId: null,
      selectedIds: [],
      setSelectedId: () => {},
      setSelectedIds: () => {},
      onSelection: () => {},
      onMultiSelection: () => {},
      openLabelDialog: (drawn: any) => setPendingExemplar(drawn),
   });

   /**
    * Runs INSID3 on this image with the given references, and hands what it finds
    * to `onAddition` like SAM3 results. Objects already annotated here are left
    * out: INSID3 finds its references again, and those need no second copy.
    */
   const runInsid3 = (references: Insid3Reference[], cfg: Insid3Config) => {
      const client = props.insid3Client;
      if (!client || !engine.fromDetections) return;
      const source = cfg.mode === "exemplar" ? "insid3-exemplar" : "insid3-annotations";
      // An exemplar names its results; references bring their own labels.
      const label = cfg.mode === "exemplar" ? cfg.label.trim() || "Exemplar" : undefined;
      setIsSam3Loading(true);
      client
         .predictReference(referencePayload(buildContext(), references, cfg))
         .then((res) => {
            res?.warnings?.forEach((w) => console.info("INSID3:", w));
            const all = res?.bboxes ?? [];
            const found = withoutDuplicates(all, props.annotations);
            const added = engine.fromDetections!(found, label);
            if (!added.length) {
               alert(all.length ? "INSID3 found only objects that are already annotated." : "INSID3 found no similar objects.");
               return;
            }
            props.onAddition?.(added, source);
         })
         .catch((err: any) => {
            console.error("INSID3 prediction failed:", err);
            alert(`INSID3 prediction failed: ${err.message}`);
         })
         .finally(() => setIsSam3Loading(false));
   };

   const startInsid3 = (cfg: Insid3Config | null) => {
      setEngineState(engine.createInitialEngineState());
      setPendingExemplar(null);
      setInsid3Config(cfg);
      if (!cfg) {
         setActiveMode(CanvasMode.NONE);
         return;
      }
      if (cfg.mode === "exemplar") {
         const next: CanvasEngine<any> = cfg.exemplarShape === "mask" ? segmentationEngine : detectionEngine;
         setExemplarEngine(next);
         setExemplarEngineState(next.createInitialEngineState());
         setActiveMode(CanvasMode.INSID3_EXEMPLAR);
         return;
      }
      setActiveMode(CanvasMode.NONE);
      const only = cfg.label.trim();
      const references = annotationsToReferences(props.annotations.filter((a) => !only || a.label === only));
      if (!references.length) {
         alert(only
            ? `There are no "${only}" annotations on this image to use as references.`
            : "Annotate at least one object on this image first: INSID3 finds the objects like it.");
         return;
      }
      runInsid3(references, cfg);
   };

   const submitExemplar = () => {
      if (activeMode === CanvasMode.INSID3_EXEMPLAR && insid3Config) {
         const reference = exemplarToReference(pendingExemplar, insid3Config.label.trim() || "object", naturalWidth, naturalHeight);
         if (!reference) {
            alert("That exemplar has no area. Please draw it again.");
            return;
         }
         runInsid3([reference], insid3Config);
         setPendingExemplar(null);
         return;
      }
      const box = toExemplarBox(pendingExemplar, naturalWidth, naturalHeight);
      if (!box) {
         alert("That exemplar has no area. Please draw it again.");
         return;
      }
      engine.runSam3Exemplar?.(box, buildContext());
      setPendingExemplar(null);
   };

   // ---------------------------------------------------------------------------
   // Draw – shell paints the base image, engine paints the overlays
   // ---------------------------------------------------------------------------
   const draw = useCallback(() => {
      const canvas = canvasRef.current;
      if (!canvas || !image) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      engine.draw(ctx, { annotations, generatedAnnotations, selectedId, selectedIds, engineState, activeMode, lineWidth, showLabels });
      if (activeMode === CanvasMode.SAM3_EXEMPLAR || activeMode === CanvasMode.INSID3_EXEMPLAR) {
         // A finished exemplar shows as a generated annotation, which is how the
         // canvas already marks something that is not part of the saved set.
         const drawn = pendingExemplar && exemplarEngine.createFromDialog(pendingExemplar, "Exemplar", []);
         exemplarEngine.draw(ctx, {
            annotations: [],
            generatedAnnotations: drawn ? [drawn] : [],
            selectedId: null,
            selectedIds: [],
            engineState: exemplarEngineState,
            activeMode: CanvasMode.DRAWING,
            lineWidth,
            showLabels: true,
         });
      }
   }, [engine, image, annotations, generatedAnnotations, selectedId, selectedIds, engineState, activeMode, lineWidth, showLabels, exemplarEngine, exemplarEngineState, pendingExemplar]);

   useEffect(() => { draw(); }, [draw]);

   // ---------------------------------------------------------------------------
   // Bring a requested annotation to the middle of the viewport
   // ---------------------------------------------------------------------------
   const centerOnAnnotation = useCallback((id: string) => {
      const api = transformContainerRef.current as ReactZoomPanPinchRef | null;
      const canvas = canvasRef.current;
      const target = annotations.find((a) => a.id === id);
      const center = target && engine.getCenter?.(target);
      const wrapper = api?.instance.wrapperComponent;
      if (!api || !canvas || !center || !wrapper) return;

      // Work in screen coordinates and apply the difference, so this stays correct
      // whatever the current zoom, pan and layout are.
      const canvasRect = canvas.getBoundingClientRect();
      const wrapperRect = wrapper.getBoundingClientRect();
      const annScreenX = canvasRect.left + (center.x / canvas.width) * canvasRect.width;
      const annScreenY = canvasRect.top + (center.y / canvas.height) * canvasRect.height;
      const dx = wrapperRect.left + wrapperRect.width / 2 - annScreenX;
      const dy = wrapperRect.top + wrapperRect.height / 2 - annScreenY;
      if (dx === 0 && dy === 0) return;

      const { positionX, positionY, scale } = api.instance.transformState;
      api.setTransform(positionX + dx, positionY + dy, scale, CENTER_ANIMATION_MS);

      // The wrapper clips the content, so the above is enough to put the
      // annotation in the middle of it. A tall image can still leave the wrapper
      // itself scrolled out of the surrounding pane, so bring that into view too.
      const pane = parentRef.current;
      if (pane && wrapper.offsetHeight > pane.clientHeight) {
         pane.scrollTo({
            top: wrapper.offsetTop + wrapper.offsetHeight / 2 - pane.clientHeight / 2,
            behavior: "smooth",
         });
      }
   }, [annotations, engine]);

   const focusNonce = props.focusRequest?.nonce;
   useEffect(() => {
      const id = props.focusRequest?.id;
      if (id) centerOnAnnotation(id);
      // Keyed on the nonce alone: re-selecting the same annotation must recentre,
      // and an unrelated re-render must not.
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [focusNonce]);

   // ---------------------------------------------------------------------------
   // Mouse dispatch – delegates to the engine
   // ---------------------------------------------------------------------------
   const dispatchMouse = (method: "onMouseDown" | "onMouseMove" | "onMouseUp" | "onMouseLeave", e: React.MouseEvent<HTMLCanvasElement>) => {
      if (isExemplarMode) exemplarEngine[method]?.(getCanvasCoordinates(e), buildExemplarContext());
      else engine[method]?.(getCanvasCoordinates(e), buildContext());
   };
   const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => dispatchMouse("onMouseDown", e);
   const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => dispatchMouse("onMouseMove", e);
   const handleMouseUp = (e: React.MouseEvent<HTMLCanvasElement>) => dispatchMouse("onMouseUp", e);
   const handleMouseLeave = (e: React.MouseEvent<HTMLCanvasElement>) => dispatchMouse("onMouseLeave", e);

   // ---------------------------------------------------------------------------
   // Label dialog confirmation
   // ---------------------------------------------------------------------------
   const saveDialog = () => {
      const created = engine.createFromDialog(pendingAnnotation, labelValue, annotations);
      if (created) {
         setAnnotations((prev) => [...prev, created]);
         props.onAddition?.([created], "manual");
      }
      setPendingAnnotation(null);
      setLabelValue("");
      setLabelDialogOpen(false);
   };

   const closeDialog = () => {
      setLabelDialogOpen(false);
      setPendingAnnotation(null);
   };

   return (
      <>
         <Paper elevation={3} sx={{ p: 1, height: "90vh", display: "flex", flexDirection: "column", gap: 1 }}>
            <Box
               ref={parentRef}
               sx={{
                  flex: 1,
                  border: "1px solid black",
                  position: "relative",
                  overflow: "auto",
                  width: "100%",
                  height: "100%",
                  "&::-webkit-scrollbar": { width: "10px", height: "10px" },
                  "&::-webkit-scrollbar-track": { background: "rgba(0,0,0,0.06)", borderRadius: "4px" },
                  "&::-webkit-scrollbar-thumb": { background: "rgba(0,0,0,0.35)", borderRadius: "4px" },
                  "&::-webkit-scrollbar-corner": { background: "transparent" },
                  scrollbarWidth: "thin",
                  scrollbarColor: "rgba(0,0,0,0.35) rgba(0,0,0,0.06)",
               }}
            >
               {displayImage ? (
                  <TransformWrapper
                     ref={transformContainerRef}
                     initialPositionX={0}
                     initialPositionY={0}
                     wheel={{ step: SCROLL_STEP }}
                     doubleClick={{ disabled: true }}
                     pinch={{ disabled: isCanvasActive }}
                     panning={{ disabled: isCanvasActive }}
                     maxScale={MAX_SCALE}
                     minScale={1}
                     // Keep the image inside its frame. Unbounded panning let a
                     // single drag at high zoom throw the image clean out of view
                     // — the further in you were, the less movement it took, and
                     // once gone there was no way back but resetting the view.
                     // It also made panning far and then zooming snap the content
                     // back, since the next wheel tick re-clamped a position the
                     // pan had been free to put out of range.
                     // Bounds cost nothing here: zoom still anchors on the
                     // pointer, the wheel still reaches maxScale, and every edge
                     // of the image is still reachable by dragging.
                     limitToBounds={true}
                     centerZoomedOut={true}
                  >
                     <Controls
                        isEditable={editable}
                        isDrawing={activeMode === CanvasMode.DRAWING}
                        isEnableBoxEdit={activeMode === CanvasMode.EDIT}
                        onToolChange={(tool) => {
                           // SAM3 carries its own configuration, so it announces its
                           // mode through handleSAM3BoxPrediction instead; stepping on
                           // it here would immediately cancel the tool the user just
                           // confirmed in the SAM3 dialog.
                           if (tool === "sam3") return;
                           setActiveMode(
                              tool === "draw" ? CanvasMode.DRAWING
                                 : tool === "edit" ? CanvasMode.EDIT
                                    : CanvasMode.NONE
                           );
                           setEngineState(engine.createInitialEngineState());
                        }}
                        isGraphEnabled={props.isGraphEnabled}
                        handleDisplayTypeSwitch={(type: string) => setGraphEnabled(type.toUpperCase() === "GRAPH")}
                        handleSAM3BoxPrediction={(mode, sam3Active, label, textPrompts, isSAHIenabled, patchSize, detectionConfidence, maskPrecision, exemplarShape) => {
                           if (sam3Active && mode === SAM3_MODES.EXEMPLAR) {
                              // Unlike the other modes, a label left blank has to clear
                              // an earlier one, or results would silently inherit it.
                              setLabelValue(label ?? "");
                              setSam3Config({
                                 patchSize: 0,
                                 detectionConfidence: detectionConfidence ?? 0.3,
                                 maskPrecision: maskPrecision ?? 0.3,
                              });
                              const next: CanvasEngine<any> = exemplarShape === "mask" ? segmentationEngine : detectionEngine;
                              setExemplarEngine(next);
                              setExemplarEngineState(next.createInitialEngineState());
                              setPendingExemplar(null);
                              setEngineState(engine.createInitialEngineState());
                              setActiveMode(CanvasMode.SAM3_EXEMPLAR);
                           } else if (sam3Active) {
                              if (label) setLabelValue(label);
                              const cfg: Sam3Config = {
                                 patchSize: isSAHIenabled ? (patchSize ?? 0) : 0,
                                 detectionConfidence: detectionConfidence ?? 0.3,
                                 maskPrecision: maskPrecision ?? 0.3,
                              };
                              setSam3Config(cfg);
                              if (mode === SAM3_MODES.TEXT_PROMPTS && textPrompts?.length) {
                                 setActiveMode(CanvasMode.SAM3_TEXT);
                                 engine.runSam3Text?.(textPrompts, buildContext({ sam3Config: cfg, labelValue: label ?? labelValue }));
                              } else {
                                 setActiveMode(CanvasMode.SAM3_CLICK);
                              }
                           } else {
                              setLabelValue("");
                              setActiveMode(CanvasMode.NONE);
                           }
                        }}
                        sam3loading={isSam3Loading}
                        isExemplarAvailable={Boolean(sam3Client.predictExemplar && engine.runSam3Exemplar)}
                        isInsid3Available={Boolean(props.insid3Client && engine.fromDetections)}
                        handleInsid3={startInsid3}
                        hasPendingExemplar={isExemplarMode && Boolean(pendingExemplar)}
                        onSubmitExemplar={submitExemplar}
                        lineWidth={lineWidth}
                        onLineWidthChange={(w) => setLineWidth(w)}
                        showLabels={showLabels}
                        onShowLabelsChange={(v) => setShowLabels(v)}
                     />
                     <TransformComponent
                        // react-zoom-pan-pinch ships the layout rules its own maths
                        // depends on in a stylesheet it injects at import time, and
                        // anything that drops that stylesheet silently breaks zooming
                        // rather than erroring. Most importantly `transform-origin`
                        // falls back to the CSS default of 50% 50%, while the library
                        // positions the content as if the origin were the top-left —
                        // so a wheel-zoom anchors on the middle of the image instead
                        // of the pointer. Pinning both values inline keeps the canvas
                        // correct regardless of whether that stylesheet is present.
                        wrapperStyle={{ width: "100%", height: "auto", overflow: "hidden", position: "relative" }}
                        contentStyle={{ width: "100%", height: "auto", display: "block", transformOrigin: "0% 0%" }}
                     >
                        {(graphEnabled && props.graph) ? props.graph : (
                           <canvas
                              ref={canvasRef}
                              width={naturalWidth}
                              height={naturalHeight}
                              onMouseDown={handleMouseDown}
                              onMouseMove={handleMouseMove}
                              onMouseUp={handleMouseUp}
                              onMouseLeave={handleMouseLeave}
                              style={{
                                 width: "100%",
                                 height: "auto",
                                 display: "block",
                                 cursor: "crosshair",
                              }}
                           />
                        )}
                     </TransformComponent>
                  </TransformWrapper>
               ) : (
                  <Box sx={{ width: "100%" }}>
                     <h2>No file selected</h2>
                     <h4 style={{ color: "rgba(0, 0, 0, 0.6)" }}>Select a file to start annotating.</h4>
                  </Box>
               )}
            </Box>
         </Paper>

         <Dialog open={labelDialogOpen} onClose={closeDialog} maxWidth="xs" fullWidth>
            <DialogTitle>{engine.dialogTitle}</DialogTitle>
            <DialogContent>
               <TextField
                  variant="filled"
                  autoFocus
                  fullWidth
                  label="Label"
                  value={labelValue}
                  onChange={(e) => setLabelValue(e.target.value)}
                  placeholder={engine.labelPlaceholder}
                  onKeyDown={(e) => { if (e.key === "Enter") saveDialog(); }}
               />
            </DialogContent>
            <DialogActions>
               <Button onClick={closeDialog}>Cancel</Button>
               <Button variant="contained" onClick={saveDialog}>Save</Button>
            </DialogActions>
         </Dialog>
      </>
   );
}

// Generic components can't be exported as-is through some React tooling paths;
// a thin non-generic wrapper keeps the public import surface stable.
const ImageCanvas = ImageCanvasInner as <T extends BaseAnnotation>(props: ImageCanvasProps<T>) => React.ReactElement;

export { ImageCanvas };
export type { ImageCanvasProps };
