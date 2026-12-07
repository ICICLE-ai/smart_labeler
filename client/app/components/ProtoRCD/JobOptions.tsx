// The less common options of the two ProtoRCD stages, so every flag of
// jobs/protorcd/{detect/run_detect.py,embed/run_embed.py} can be set from the form.
// Each is an Accordion.Item, shown in the stage's "Advanced" accordion.
import { Accordion, Checkbox, NumberInput, Select, SimpleGrid, Stack, Text } from "@mantine/core";
import { IconAdjustmentsHorizontal } from "@tabler/icons-react";
import FormikTapisFileWrapper from "~/components/FileExplorer/FormikTapisFileWrapper";
import type { DetectConfig, EmbedConfig, LogLevel } from "./api";

interface FormLike<T> {
   values: T;
   setFieldValue: (field: string, value: unknown) => unknown;
}

const LOG_LEVELS: LogLevel[] = ["DEBUG", "INFO", "WARNING", "ERROR"];

/** A number that may be left empty (null), meaning "use the stage's own default". */
function OptionalNumber<T>({ form, name, label, description, placeholder, ...props }: {
   form: FormLike<T>;
   name: keyof T & string;
   label: string;
   description?: string;
   placeholder?: string;
   min?: number;
   max?: number;
   step?: number;
   decimalScale?: number;
}) {
   const value = form.values[name] as unknown as number | null;
   return (
      <NumberInput label={label} description={description} placeholder={placeholder ?? "default"} value={value ?? ""}
         onChange={(v) => form.setFieldValue(name, v === "" || v === null ? null : Number(v))} {...props} />
   );
}

function NumberOption<T>({ form, name, ...props }: {
   form: FormLike<T>;
   name: keyof T & string;
   label: string;
   description?: string;
   min?: number;
   max?: number;
   step?: number;
   decimalScale?: number;
}) {
   return (
      <NumberInput value={form.values[name] as unknown as number}
         onChange={(v) => form.setFieldValue(name, typeof v === "number" ? v : Number(v))} {...props} />
   );
}

function Flag<T>({ form, name, label, description }: {
   form: FormLike<T>;
   name: keyof T & string;
   label: string;
   description?: string;
}) {
   return (
      <Checkbox label={label} description={description} checked={!!form.values[name]}
         onChange={(e) => form.setFieldValue(name, e.currentTarget.checked)} />
   );
}

function LogLevelSelect<T extends { log_level: LogLevel }>({ form }: { form: FormLike<T> }) {
   return (
      <Select label="Log level" data={LOG_LEVELS} value={form.values.log_level} allowDeselect={false}
         description="DEBUG adds per-image detail" onChange={(v) => form.setFieldValue("log_level", v ?? "INFO")} />
   );
}

export function DetectOptions({ form }: { form: FormLike<DetectConfig> }) {
   return (
      <Accordion.Item value="options">
         <Accordion.Control icon={<IconAdjustmentsHorizontal size={16} />}>More options</Accordion.Control>
         <Accordion.Panel>
            <Stack gap="sm">
               <Text size="xs" c="dimmed">Leave a box empty to use ProtoRCD's default.</Text>
               <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  <OptionalNumber form={form} name="min_box_size" label="Smallest box (px)" min={1}
                     description="Drop boxes narrower or shorter than this" placeholder="no limit" />
                  <OptionalNumber form={form} name="max_box_size" label="Largest box (px)" min={1}
                     description="Drop boxes wider or taller than this" placeholder="no limit" />
               </SimpleGrid>
               {form.values.use_sahi && (
                  <SimpleGrid cols={{ base: 1, sm: 2 }}>
                     <OptionalNumber form={form} name="overlap_h" label="Vertical tile overlap" min={0} max={0.9} step={0.05}
                        decimalScale={2} placeholder={`${form.values.overlap} (tile overlap)`} />
                     <OptionalNumber form={form} name="overlap_w" label="Horizontal tile overlap" min={0} max={0.9} step={0.05}
                        decimalScale={2} placeholder={`${form.values.overlap} (tile overlap)`} />
                     <NumberOption form={form} name="containment_thresh" label="Containment threshold" min={0} max={1} step={0.05}
                        decimalScale={2} description="Merging tiles: drop a box mostly inside another…" />
                     <NumberOption form={form} name="area_ratio_thresh" label="Area ratio threshold" min={0} max={1} step={0.05}
                        decimalScale={2} description="…if it is at most this fraction of the other's area" />
                  </SimpleGrid>
               )}
               <FormikTapisFileWrapper name="config_path" label="Detector config (YAML, optional)"
                  description="A ProtoRCD SAM3 config file; the options on this form override it."
                  systemId={(form.values as DetectConfig).system} files dirs={false} />
               <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  <LogLevelSelect form={form} />
               </SimpleGrid>
               <Flag form={form} name="compile_model" label="Compile the model (torch.compile)"
                  description="Slower start, faster on large folders" />
               <Flag form={form} name="overwrite" label="Start over"
                  description="Ignore the checkpoint a previous, interrupted run left and process every image again" />
               <Flag form={form} name="keep_partial" label="Keep the checkpoint file"
                  description="Leave proposals.coco.json.partial.jsonl after the COCO file is written" />
            </Stack>
         </Accordion.Panel>
      </Accordion.Item>
   );
}

export function EmbedOptions({ form }: { form: FormLike<EmbedConfig> }) {
   const debiased = form.values.models.includes("dinov3_debiased");
   return (
      <Accordion.Item value="options">
         <Accordion.Control icon={<IconAdjustmentsHorizontal size={16} />}>More options</Accordion.Control>
         <Accordion.Panel>
            <Stack gap="sm">
               <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  {/* Jobs on this computer choose their device next to "Run on". */}
                  {form.values.run_on !== "local" && (
                     <Select label="Device" allowDeselect={false} value={form.values.device}
                        data={[{ value: "cuda", label: "GPU (cuda)" }, { value: "cpu", label: "CPU (slow; no GPU requested)" }]}
                        onChange={(v) => form.setFieldValue("device", v ?? "cuda")} />
                  )}
                  <LogLevelSelect form={form} />
                  {debiased && (
                     <NumberOption form={form} name="svd_components" label="Debiasing SVD components" min={1}
                        description="Rank of the positional bias removed from DINOv3" />
                  )}
               </SimpleGrid>
               <Flag form={form} name="overwrite" label="Recompute existing files"
                  description="By default a model whose .npz already exists in the output directory is skipped" />
            </Stack>
         </Accordion.Panel>
      </Accordion.Item>
   );
}
