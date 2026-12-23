import DrawSharp from "@mui/icons-material/DrawSharp";
import Refresh from "@mui/icons-material/Refresh";
import ZoomIn from "@mui/icons-material/ZoomIn";
import ZoomOut from "@mui/icons-material/ZoomOut";
import CropSquareIcon from '@mui/icons-material/CropSquare';
import SsidChartIcon from '@mui/icons-material/SsidChart';
import ImageIcon from '@mui/icons-material/Image';
import AutoFixHighIcon from '@mui/icons-material/AutoFixHigh';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import { Accordion, AccordionDetails, AccordionSummary, Box, Button, ButtonGroup, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Divider, IconButton, MenuItem, Switch, TextField, Tooltip, Typography } from "@mui/material";
import { useEffect, useRef, useState } from "react";
import { useControls } from "react-zoom-pan-pinch";
import { SAM3_MODES } from "./utils";
import { INSID3_ADVANCED_DEFAULTS, type ExemplarShape, type Insid3Advanced, type Insid3Config, type Insid3Mode } from "./types";

/** A number field's text as an optional number: blank means "use the service default". */
const optionalNumber = (text: string): number | undefined => (text.trim() === "" ? undefined : Number(text));

/**
 * INSID3 runs at a multiple of 16 (its patch size), so round to one. No upper
 * cap here: what fits depends on the GPU the service landed on, and INSID3
 * answers a size that does not fit with the largest size to try instead.
 */
const toImageSize = (n?: number) => (n && n > 0 ? Math.max(16, Math.round(n / 16) * 16) : undefined);

type AssistModel = "sam3" | "insid3";

/**
 * The mutually exclusive canvas tools this toolbar owns.
 *
 * Deliberately one value rather than a boolean per tool. Each tool used to report
 * through its own callback, so switching between two of them fired both — and
 * whichever effect React happened to run last decided the canvas mode. Going from
 * Edit to Draw therefore lit the Draw icon while leaving the canvas in NONE, and
 * the only way out was to click twice. One value cannot disagree with itself.
 */
export type CanvasTool = "none" | "draw" | "edit" | "sam3";

const Controls = (props: {
   isEditable: boolean;
   isDrawing: boolean;
   isEnableBoxEdit: boolean;
   /** Fired once per tool change, with the single tool now active. */
   onToolChange: (tool: CanvasTool) => void;
   isGraphEnabled?: boolean;
   handleDisplayTypeSwitch?: (type: string) => void;
   handleSAM3BoxPrediction?: (mode: string, sam3Prediction: boolean, labelValue?: string, textPrompts?: string[], isSAHIenabled?: boolean, patchSize?: number, detectionConfidence?: number, maskPrecision?: number, exemplarShape?: ExemplarShape) => void;
   sam3loading?: boolean;
   /** Offers the exemplar mode. Off when the SAM3 client or the engine cannot run it. */
   isExemplarAvailable?: boolean;
   /** A drawn exemplar is waiting to be submitted. */
   hasPendingExemplar?: boolean;
   onSubmitExemplar?: () => void;
   /** Offers INSID3 as the model in the AI-assisted annotation dialog. */
   isInsid3Available?: boolean;
   /** Starts INSID3 with the chosen settings, or stops it with null. */
   handleInsid3?: (config: Insid3Config | null) => void;
   onResetAllControls?: () => void;
   lineWidth?: number;
   onLineWidthChange?: (width: number) => void;
   /** Whether label badges/text render on the canvas. Boxes/masks always render regardless. Default: disabled. */
   showLabels?: boolean;
   onShowLabelsChange?: (show: boolean) => void;
}) => {
   const { zoomIn, zoomOut, resetTransform } = useControls();

   const LINE_WIDTHS = [2, 4, 8] as const;
   const currentLineWidth = props.lineWidth ?? 8;
   const handleLineWidthCycle = () => {
      const idx = LINE_WIDTHS.indexOf(currentLineWidth as 2 | 4 | 8);
      const next = LINE_WIDTHS[(idx + 1) % LINE_WIDTHS.length];
      props.onLineWidthChange?.(next);
   };
   const lineWidthLabel = currentLineWidth === 2 ? "Thin" : currentLineWidth === 4 ? "Normal" : "Thick";

   const [tool, setTool] = useState<CanvasTool>(
      props.isDrawing ? "draw" : props.isEnableBoxEdit ? "edit" : "none"
   );
   const isDrawing = tool === "draw";
   const isEnableBoxEdit = tool === "edit";
   const isSAM3 = tool === "sam3";
   const [inGraphMode, setInGraphMode] = useState(false);
   const [openDialog, setOpenDialog] = useState(false);
   const [labelValue, setLabelValue] = useState("");
   const [mode, setMode] = useState<SAM3_MODES>(SAM3_MODES.SINGLE_CLICK);
   const [exemplarShape, setExemplarShape] = useState<ExemplarShape>("box");
   const [textPrompts, setTextPrompts] = useState<string[]>([]);
   const [patchSize, setPatchSize] = useState<number>(640);
   const [isSAHIenabled, setIsSAHIenabled] = useState(false);
   const [detectionConfidence, setDetectionConfidence] = useState<number>(0.3);
   const [maskPrecision, setMaskPrecision] = useState<number>(0.3);
   const [model, setModel] = useState<AssistModel>("sam3");
   const [insid3Mode, setInsid3Mode] = useState<Insid3Mode>("exemplar");
   const [minArea, setMinArea] = useState<number>(64);
   const [advanced, setAdvanced] = useState<Insid3Advanced>(INSID3_ADVANCED_DEFAULTS);
   const setAdv = (patch: Partial<Insid3Advanced>) => setAdvanced((prev) => ({ ...prev, ...patch }));
   const isInsid3 = model === "insid3" && Boolean(props.isInsid3Available);

   const stopAssist = () => {
      props.handleSAM3BoxPrediction?.("", false);
      props.handleInsid3?.(null);
   };

   // Skips the very first run so mounting does not re-assert a mode the parent
   // already holds.
   const reportedTool = useRef(tool);
   useEffect(() => {
      if (reportedTool.current === tool) return;
      reportedTool.current = tool;
      props.onToolChange(tool);
   }, [tool]);

   useEffect(() => {
      if (props.onResetAllControls) {
         props.onResetAllControls();
      }
   }, [props.onResetAllControls]);

   const resetAllControls = () => {
      setTool("none");
      setInGraphMode(false);
      setOpenDialog(false);
      setLabelValue("");
      setTextPrompts([]);
      setPatchSize(640);
      setDetectionConfidence(0.3);
      setMaskPrecision(0.3);
      stopAssist();
   };

   // Listen for reset signal from parent
   useEffect(() => {
      const handleResetSignal = () => resetAllControls();
      window.addEventListener("canvas-escape-pressed", handleResetSignal);
      return () => window.removeEventListener("canvas-escape-pressed", handleResetSignal);
   }, []);

   return (
      <>
         <div
            style={{
               position: "sticky",
               top: 0,
               right: 0,
               zIndex: 10,
               background: "rgba(255,255,255,0.92)",
               backdropFilter: "blur(4px)",
               borderRadius: "0 0 0 8px",
               boxShadow: "0 2px 8px rgba(0,0,0,0.12)",
               display: "flex",
               alignItems: "center",
               justifyContent: "flex-end",
               paddingLeft: "16px",
               marginLeft: "auto",
            }}
         >
         <div
            className="tools"
            style={{
               display: "flex",
               alignItems: "center",
               justifyContent: "flex-end",
            }}
         >
            <ButtonGroup variant="text">
               <Tooltip title="Zoom-in">
                  <IconButton
                     onClick={() => zoomIn()}
                     disabled={props.isDrawing}
                     color="primary"
                  >
                     <ZoomIn></ZoomIn>
                  </IconButton>
               </Tooltip>
               <Tooltip title="Zoom-out">
                  <IconButton
                     onClick={() => zoomOut()}
                     disabled={props.isDrawing}
                     color="primary"
                  >
                     <ZoomOut></ZoomOut>
                  </IconButton>
               </Tooltip>
               <Tooltip title="refresh">
                  <IconButton onClick={() => resetTransform()} color="primary">
                     <Refresh></Refresh>
                  </IconButton>
               </Tooltip>
            </ButtonGroup>
            <Divider orientation="vertical" flexItem />
            <Tooltip
               title="Draw"
               onClick={() => {
                  // Leaving SAM3 has to be announced separately: it carries config
                  // the tool channel does not.
                  if (isSAM3) stopAssist();
                  setTool((prev) => (prev === "draw" ? "none" : "draw"));
               }}
            >
               <IconButton
                  disabled={!props.isEditable}
               >
                  <DrawSharp
                     sx={{
                        color: !isDrawing ? "black" : "orange",
                     }}
                  ></DrawSharp>
               </IconButton>
            </Tooltip>
            <Divider orientation="vertical" flexItem />
            <Tooltip
               title="Edit Box"
               onClick={() => {
                  if (isSAM3) stopAssist();
                  setTool((prev) => (prev === "edit" ? "none" : "edit"));
               }}
            >
               <IconButton
                  disabled={!props.isEditable}
               >
                  <CropSquareIcon
                     sx={{
                        color: !isEnableBoxEdit ? "black" : "orange",
                     }}
                  ></CropSquareIcon>
               </IconButton>
            </Tooltip>
            <Divider orientation="vertical" flexItem />
            <Tooltip
               title="Graph Mode"
               onClick={() => {
                  resetTransform();
                  setInGraphMode(true);
                  setTool("none");
                  props.handleDisplayTypeSwitch && props.handleDisplayTypeSwitch('GRAPH');
               }}
            >
               <IconButton
                  disabled={!props.isGraphEnabled}
               >
                  <SsidChartIcon
                     sx={{
                        color: props.isGraphEnabled ? !inGraphMode ? "black" : "orange" : "lightgrey",
                     }}
                  ></SsidChartIcon>
               </IconButton>
            </Tooltip>
            <Tooltip
               title="Image Mode"
               onClick={() => {
                  setInGraphMode(false);
                  props.handleDisplayTypeSwitch && props.handleDisplayTypeSwitch('IMAGE');
               }}
            >
               <IconButton
               >
                  <ImageIcon
                     sx={{
                        color: inGraphMode ? "black" : "orange",
                     }}
                  ></ImageIcon>
               </IconButton>
            </Tooltip>
            <Divider orientation="vertical" flexItem />
            <Tooltip title={`Box stroke: ${lineWidthLabel} (${currentLineWidth}px) – click to cycle`}>
               <IconButton onClick={handleLineWidthCycle}>
                  <Box component="span" sx={{ display: "inline-flex", flexDirection: "column", gap: "3px", alignItems: "center", justifyContent: "center", height: 24 }}>
                     {([2, 4, 8] as const).map((w) => (
                        <Box key={w} sx={{ width: 18, height: `${w / 2}px`, minHeight: `${w / 2}px`, backgroundColor: currentLineWidth >= w ? "#1976d2" : "#bdbdbd", borderRadius: 0.5 }} />
                     ))}
                  </Box>
               </IconButton>
            </Tooltip>
            <Divider orientation="vertical" flexItem />
            <Tooltip title={props.showLabels ? "Labels shown – click to hide" : "Labels hidden – click to show"}>
               <Box sx={{ display: "flex", alignItems: "center", px: 0.5 }}>
                  <Switch
                     size="small"
                     checked={props.showLabels ?? false}
                     onChange={(e) => props.onShowLabelsChange?.(e.target.checked)}
                  />
               </Box>
            </Tooltip>
            <Divider orientation="vertical" flexItem />
            <Tooltip
               title={props.isInsid3Available ? "AI Assisted Annotation (SAM3 / INSID3)" : "SAM3 Segmentation Assisted Annotation"}
            >
               <>
                  <IconButton
                     disabled={!props.isEditable}
                     onClick={() => {
                        setOpenDialog(true);
                     }}
                  >
                     <AutoFixHighIcon
                        sx={{
                           color: !isSAM3 ? "black" : "orange",
                        }}
                     ></AutoFixHighIcon>
                  </IconButton>
               </>
            </Tooltip>
         </div>
         {props.hasPendingExemplar && (
            <Button
               size="small"
               variant="contained"
               disabled={props.sam3loading}
               onClick={() => props.onSubmitExemplar?.()}
               sx={{ mx: 1, whiteSpace: "nowrap", flexShrink: 0 }}
            >
               Find similar
            </Button>
         )}
         {props.sam3loading && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
               <CircularProgress size={20} />
               <Typography variant="body2" color="text.secondary" fontWeight={500}>
                  Prediction in progress...
               </Typography>
            </Box>
         )}
         </div>
         <Dialog
            open={openDialog}
            onClose={() => {
               setOpenDialog(false);
            }}
            maxWidth="xs"
            fullWidth
            // Clicks on the canvas don't take focus, so focus handed back to the wand
            // button would stay there, and the Enter that closes an exemplar polygon
            // would also press the button and reopen this dialog.
            disableRestoreFocus
         >
            <DialogTitle sx={{ fontFamily: "system-ui" }}>
               Segmentation Assisted Annotation ({isInsid3 ? "INSID3" : "SAM3"})
            </DialogTitle>
            <DialogContent>
               {props.isInsid3Available && (
                  <TextField
                     select
                     fullWidth
                     label="Model"
                     value={model}
                     onChange={(e) => setModel(e.target.value as AssistModel)}
                     variant="filled"
                     sx={{ mb: 2 }}
                  >
                     <MenuItem value="sam3">SAM3</MenuItem>
                     <MenuItem value="insid3">INSID3 (reference-guided)</MenuItem>
                  </TextField>
               )}
               {isInsid3 ? (
                  <>
                     <TextField
                        select
                        fullWidth
                        label="Mode"
                        value={insid3Mode}
                        onChange={(e) => setInsid3Mode(e.target.value as Insid3Mode)}
                        variant="filled"
                        helperText={insid3Mode === "exemplar"
                           ? "Draw one example on this image, then choose Find similar."
                           : "The objects already annotated on this image are the examples. More examples per label work better."}
                        sx={{ mb: 2 }}
                     >
                        <MenuItem value="exemplar">Exemplar</MenuItem>
                        <MenuItem value="annotations">Annotated objects on this image</MenuItem>
                     </TextField>
                     {insid3Mode === "exemplar" && (
                        <TextField
                           select
                           fullWidth
                           label="Draw exemplar as"
                           value={exemplarShape}
                           onChange={(e) => setExemplarShape(e.target.value as ExemplarShape)}
                           variant="filled"
                           helperText="A mask is used as drawn; a box is turned into a mask of the object inside it."
                           sx={{ mb: 2 }}
                        >
                           <MenuItem value="box">Box</MenuItem>
                           <MenuItem value="mask">Mask</MenuItem>
                        </TextField>
                     )}
                     <TextField
                        variant="filled"
                        autoFocus
                        fullWidth
                        label={insid3Mode === "exemplar" ? "Label" : "Only this label (optional)"}
                        value={labelValue}
                        onChange={(e) => setLabelValue(e.target.value)}
                        placeholder={insid3Mode === "exemplar" ? "e.g., person, cat" : "Leave blank to use every label"}
                     />
                     <TextField
                        variant="filled"
                        fullWidth
                        label="Minimum object area (pixels)"
                        type="number"
                        value={minArea}
                        onChange={(e) => setMinArea(Math.max(0, Number(e.target.value)))}
                        helperText="Objects smaller than this are dropped."
                        sx={{ mt: 2 }}
                     />
                     <Box sx={{ mt: 2, mb: 1 }}>
                        <Typography variant="body2" sx={{ mb: 0.5 }}>Enable SAHI</Typography>
                        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>
                           Tiles the image before inference, which helps with small or densely packed objects in large images.
                        </Typography>
                        <Button
                           variant={isSAHIenabled ? "contained" : "outlined"}
                           onClick={() => setIsSAHIenabled(!isSAHIenabled)}
                           fullWidth
                        >
                           {isSAHIenabled ? "SAHI Enabled" : "SAHI Disabled"}
                        </Button>
                     </Box>
                     {isSAHIenabled && (
                        <TextField
                           variant="filled"
                           fullWidth
                           label="Tile size (pixels)"
                           type="number"
                           value={patchSize}
                           onChange={(e) => setPatchSize(Math.max(0, Number(e.target.value)))}
                           sx={{ mt: 1 }}
                        />
                     )}
                     {isSAHIenabled && (
                        <TextField
                           variant="filled"
                           fullWidth
                           label="Tile overlap (0–0.9)"
                           type="number"
                           value={advanced.overlapRatio}
                           onChange={(e) => setAdv({ overlapRatio: Math.min(0.9, Math.max(0, Number(e.target.value))) })}
                           inputProps={{ min: 0, max: 0.9, step: 0.05 }}
                           sx={{ mt: 1 }}
                        />
                     )}
                     <Accordion disableGutters elevation={0} sx={{ mt: 2, border: "1px solid", borderColor: "divider", "&:before": { display: "none" } }}>
                        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                           <Typography variant="body2">Advanced</Typography>
                        </AccordionSummary>
                        <AccordionDetails>
                           <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>
                              Blank fields use the INSID3 service's own defaults.
                           </Typography>
                           <TextField
                              variant="filled"
                              fullWidth
                              label="Image size (pixels)"
                              type="number"
                              value={advanced.imageSize ?? ""}
                              onChange={(e) => setAdv({ imageSize: optionalNumber(e.target.value) })}
                              placeholder="Service default"
                              helperText="Resolution INSID3 runs at, rounded to a multiple of 16. Larger (e.g. 1024) finds small objects better but is slower and needs more GPU memory; if the GPU cannot fit it, INSID3 says which size to use."
                              inputProps={{ min: 16, step: 16 }}
                           />
                           <TextField
                              variant="filled"
                              fullWidth
                              label="Tau (clustering threshold, 0–1)"
                              type="number"
                              value={advanced.tau ?? ""}
                              onChange={(e) => setAdv({ tau: optionalNumber(e.target.value) })}
                              placeholder="Service default"
                              helperText="Lower splits objects into finer pieces; raise it if objects come back in fragments."
                              inputProps={{ min: 0.01, max: 1, step: 0.05 }}
                              sx={{ mt: 2 }}
                           />
                           <TextField
                              variant="filled"
                              fullWidth
                              label="Merge threshold (0–1)"
                              type="number"
                              value={advanced.mergeThreshold ?? ""}
                              onChange={(e) => setAdv({ mergeThreshold: optionalNumber(e.target.value) })}
                              placeholder="Service default"
                              helperText="Higher keeps fewer, stronger matches; lower finds more, with more false matches."
                              inputProps={{ min: 0, max: 1, step: 0.05 }}
                              sx={{ mt: 2 }}
                           />
                           <TextField
                              select
                              fullWidth
                              label="Mask refinement"
                              value={advanced.maskRefiner ?? ""}
                              onChange={(e) => setAdv({ maskRefiner: (e.target.value || undefined) as Insid3Advanced["maskRefiner"] })}
                              variant="filled"
                              helperText="CRF snaps mask edges to image edges; slower."
                              sx={{ mt: 2 }}
                           >
                              <MenuItem value="">Service default</MenuItem>
                              <MenuItem value="bilinear">Bilinear (fast)</MenuItem>
                              <MenuItem value="crf">CRF (sharper edges)</MenuItem>
                           </TextField>
                           {advanced.maskRefiner === "crf" && (
                              <TextField
                                 variant="filled"
                                 fullWidth
                                 label="CRF size (pixels)"
                                 type="number"
                                 value={advanced.crfSize ?? ""}
                                 onChange={(e) => setAdv({ crfSize: optionalNumber(e.target.value) })}
                                 placeholder="Service default"
                                 helperText="Resolution the CRF refines at."
                                 sx={{ mt: 2 }}
                              />
                           )}
                           <TextField
                              select
                              fullWidth
                              label="Box examples become"
                              value={advanced.referenceBoxMasks}
                              onChange={(e) => setAdv({ referenceBoxMasks: e.target.value as Insid3Advanced["referenceBoxMasks"] })}
                              variant="filled"
                              helperText="How a box example is turned into a mask. 'Whole box' helps when SAM3 outlines only part of the object."
                              sx={{ mt: 2 }}
                           >
                              <MenuItem value="sam3">The object, traced by SAM3</MenuItem>
                              <MenuItem value="box">The whole box</MenuItem>
                           </TextField>
                           <TextField
                              variant="filled"
                              fullWidth
                              label="Max examples per label"
                              type="number"
                              value={advanced.maxShots}
                              onChange={(e) => setAdv({ maxShots: Math.max(1, Math.round(Number(e.target.value)) || 1) })}
                              helperText="Beyond this many, examples are sampled evenly."
                              inputProps={{ min: 1, step: 1 }}
                              sx={{ mt: 2 }}
                           />
                           <TextField
                              variant="filled"
                              fullWidth
                              label="Merge overlap (NMS IoU, 0–1)"
                              type="number"
                              value={advanced.nmsIou}
                              onChange={(e) => setAdv({ nmsIou: Math.min(1, Math.max(0, Number(e.target.value))) })}
                              helperText="Overlap at which duplicate detections, e.g. from neighbouring tiles, are merged."
                              inputProps={{ min: 0, max: 1, step: 0.05 }}
                              sx={{ mt: 2 }}
                           />
                           <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", mt: 1 }}>
                              <Typography variant="body2">Merge across labels</Typography>
                              <Switch
                                 checked={advanced.classAgnosticNms}
                                 onChange={(e) => setAdv({ classAgnosticNms: e.target.checked })}
                              />
                           </Box>
                           <Button size="small" sx={{ mt: 1 }} onClick={() => setAdvanced(INSID3_ADVANCED_DEFAULTS)}>
                              Reset advanced settings
                           </Button>
                        </AccordionDetails>
                     </Accordion>
                  </>
               ) : (<>
               <TextField
                  select
                  fullWidth
                  label="Mode"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as SAM3_MODES)}
                  variant="filled"
                  // Deliberately non-native: the browser's native <select> popup is
                  // positioned by the OS in screen coordinates, which is a known
                  // Chromium bug on multi-monitor setups with mixed display scaling
                  // — the dropdown can render on the wrong monitor entirely. MUI's
                  // JS-rendered Menu positions itself from the DOM instead, so it
                  // can't jump screens.
                  sx={{ mb: 2 }}
               >
                  <MenuItem value={SAM3_MODES.SINGLE_CLICK}>Single Click</MenuItem>
                  <MenuItem value={SAM3_MODES.TEXT_PROMPTS}>Text Prompt</MenuItem>
                  {props.isExemplarAvailable && <MenuItem value={SAM3_MODES.EXEMPLAR}>Exemplar</MenuItem>}
               </TextField>
                  {mode === SAM3_MODES.EXEMPLAR && (
                     <TextField
                        select
                        fullWidth
                        label="Draw exemplar as"
                        value={exemplarShape}
                        onChange={(e) => setExemplarShape(e.target.value as ExemplarShape)}
                        variant="filled"
                        helperText="Draw one example on the image, then choose Find similar. A mask is sent as the box around it."
                        sx={{ mb: 2 }}
                     >
                        <MenuItem value="box">Box</MenuItem>
                        <MenuItem value="mask">Mask</MenuItem>
                     </TextField>
                  )}
                  {mode !== SAM3_MODES.TEXT_PROMPTS ?
                    <TextField
                      variant="filled"
                      autoFocus
                      fullWidth
                      label="Label"
                      value={labelValue}
                      onChange={(e) => setLabelValue(e.target.value)}
                      placeholder={"e.g., person, cat"}
                    /> : (
                      <TextField
                        variant="filled"
                        autoFocus
                        fullWidth
                        value={textPrompts}
                        label="Text Prompt/s"
                        onChange={(e) => setTextPrompts(e.target.value.split(","))}
                        placeholder="Enter prompts separated by commas"
                      />
                    )}
                  {mode !== SAM3_MODES.EXEMPLAR && <Box sx={{ mt: 2, mb: 1 }}>
                     <Typography variant="body2" sx={{ mb: 0.5 }}>Enable SAHI</Typography>
                     <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>
                        SAHI (Slicing Aided Hyper Inference) divides the image into overlapping tiles before running inference. This significantly improves detection of small or densely packed objects in large images.
                     </Typography>
                     <Button
                        variant={isSAHIenabled ? "contained" : "outlined"}
                        onClick={() => setIsSAHIenabled(!isSAHIenabled)}
                        fullWidth
                     >
                        {isSAHIenabled ? "SAHI Enabled" : "SAHI Disabled"}
                     </Button>
                  </Box>}
                  {mode !== SAM3_MODES.EXEMPLAR && isSAHIenabled && (
                     <TextField
                        variant="filled"
                        fullWidth
                        label="Crop Size (patch_size)"
                        type="number"
                        value={patchSize}
                        onChange={(e) => setPatchSize(Math.max(0, Number(e.target.value)))}
                        placeholder="Enter crop size for SAHI (e.g., 640)"
                        helperText="Tile size in pixels used to slice the image. Smaller values catch finer details; larger values are faster."
                        sx={{ mt: 1 }}
                     />
                  )}
                  <TextField
                     variant="filled"
                     fullWidth
                     label="Detection Confidence"
                     type="number"
                     value={detectionConfidence}
                     onChange={(e) => setDetectionConfidence(Math.min(1, Math.max(0, Number(e.target.value))))}
                     inputProps={{ min: 0, max: 1, step: 0.05 }}
                     helperText="Minimum confidence score (0–1) a detection must reach to be kept. Raise this to reduce false positives; lower it to catch more candidates."
                     sx={{ mt: 2 }}
                  />
                  <TextField
                     variant="filled"
                     fullWidth
                     label="Mask Precision"
                     type="number"
                     value={maskPrecision}
                     onChange={(e) => setMaskPrecision(Math.min(1, Math.max(0, Number(e.target.value))))}
                     inputProps={{ min: 0, max: 1, step: 0.05 }}
                     helperText="Controls how closely the mask contour follows object boundaries (0–1). Higher values produce finer, more detailed outlines; lower values give smoother, simplified shapes."
                     sx={{ mt: 2 }}
                  />
               </>)}
            </DialogContent>
            <DialogActions>
               <Button
                  onClick={() => {
                     setOpenDialog(false);
                     setTool((prev) => (prev === "sam3" ? "none" : prev));
                     props.handleSAM3BoxPrediction && props.handleSAM3BoxPrediction(mode, false, "", [], false, 640, 0.3, 0.3);
                     props.handleInsid3?.(null);
                     setLabelValue("");
                     setTextPrompts([]);
                  }}
               >
                  Exit
               </Button>
               <Button variant="contained" onClick={() => {
                  setTool("sam3");
                  if (isInsid3) {
                     props.handleInsid3?.({
                        mode: insid3Mode,
                        label: labelValue,
                        exemplarShape,
                        minArea,
                        isSahi: isSAHIenabled,
                        tileSize: patchSize,
                        advanced: {
                           ...advanced,
                           imageSize: toImageSize(advanced.imageSize),
                           // INSID3 rejects tau <= 0; a cleared or out-of-range value falls back to its default.
                           tau: advanced.tau !== undefined && advanced.tau > 0 ? Math.min(1, advanced.tau) : undefined,
                           mergeThreshold: advanced.mergeThreshold === undefined ? undefined : Math.min(1, Math.max(0, advanced.mergeThreshold)),
                           crfSize: advanced.crfSize && advanced.crfSize > 0 ? Math.round(advanced.crfSize) : undefined,
                        },
                     });
                  } else {
                     props.handleSAM3BoxPrediction && props.handleSAM3BoxPrediction(mode, true, labelValue, textPrompts, isSAHIenabled, patchSize, detectionConfidence, maskPrecision, exemplarShape);
                  }
                  setOpenDialog(false);
               }}>
                  Enter
               </Button>
            </DialogActions>
         </Dialog>
      </>
   );
};

export default Controls;
