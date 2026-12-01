import {
   Alert,
   Anchor,
   Badge,
   Button,
   Code,
   CopyButton,
   Group,
   NumberInput,
   Paper,
   SimpleGrid,
   Stack,
   Tabs,
   TagsInput,
   Text,
   TextInput,
   Tooltip,
} from "@mantine/core";
import { IconCheck, IconCopy, IconDownload, IconEye, IconFileCode, IconTerminal2 } from "@tabler/icons-react";
import { useEffect, useState } from "react";
import {
   clusterDefaults,
   createScript,
   scriptUrl,
   type ClusterSettings,
   type ProtoRCDRecord,
   type Stage,
   type StageScript,
} from "./api";

/** A shell command block with a copy button. */
function Command({ lines, label }: { lines: string[]; label: string }) {
   const text = lines.join("\n");
   return (
      <Paper withBorder radius="sm" p="xs" bg="var(--mantine-color-dark-8)" pos="relative" aria-label={label}>
         <Code block bg="transparent" c="gray.0" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all", paddingRight: 36 }}>
            {text}
         </Code>
         <CopyButton value={text}>
            {({ copied, copy }) => (
               <Tooltip label={copied ? "Copied" : "Copy"}>
                  <Button size="compact-xs" variant="subtle" color={copied ? "teal" : "gray"} onClick={copy}
                     pos="absolute" top={6} right={6} aria-label={`Copy: ${label}`}>
                     {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                  </Button>
               </Tooltip>
            )}
         </CopyButton>
      </Paper>
   );
}

/** The stage's config fields a script depends on, compared to tell a stale script apart. */
const differs = (config: object, saved: object) =>
   Object.keys(saved).some((k) => {
      const norm = (v: unknown) => JSON.stringify(k === "text_prompt" && typeof v === "string" ? [v] : v ?? null);
      return norm((config as Record<string, unknown>)[k]) !== norm((saved as Record<string, unknown>)[k]);
   });

/**
 * Run a stage on the cluster yourself instead of through Tapis: Slurm and container
 * settings, then two scripts generated from the form, one for `sbatch` and one to run
 * in a terminal with the log streaming live. Both are fetched with a plain curl.
 */
export function ScriptRunPanel({ stage, pipeId, token, config, record, disabled, check, onCreated, extra }: {
   stage: Stage;
   pipeId: string;
   token: string;
   /** The stage's form values. */
   config: { system: string } & object;
   record: ProtoRCDRecord | null;
   disabled: boolean;
   /** Checks the form's paths before generating; returns a problem to show, or null. */
   check: () => Promise<string | null>;
   onCreated: () => void;
   /** Shown under the commands (e.g. "use these outputs for triage"). */
   extra?: (script: StageScript) => React.ReactNode;
}) {
   const latest = record?.scripts?.[stage] ?? null;
   const account = record?.script_defaults?.account ?? "";
   const [cluster, setCluster] = useState<ClusterSettings>(() => latest?.cluster ?? clusterDefaults(config.system, account));
   const [busy, setBusy] = useState(false);
   const [error, setError] = useState<string | null>(null);
   const [shown, setShown] = useState<{ kind: string; text: string } | null>(null);

   // Start from the last script's settings once the record arrives, else the system's defaults.
   const latestId = latest?.id;
   useEffect(() => {
      setCluster(latest?.cluster ?? clusterDefaults(config.system, account));
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [latestId, account]);

   const set = <K extends keyof ClusterSettings>(key: K, value: ClusterSettings[K]) =>
      setCluster((c) => ({ ...c, [key]: value }));

   const generate = async () => {
      setError(null);
      const problem = await check();
      if (problem) return setError(problem);
      setBusy(true);
      const res = await createScript(pipeId, token, stage, config, cluster);
      setBusy(false);
      if (!res.ok) return setError(res.detail ?? "The scripts could not be generated.");
      setShown(null);
      onCreated();
   };

   const view = async (kind: "sbatch" | "interactive") => {
      if (shown?.kind === kind) return setShown(null);
      const text = await fetch(scriptUrl(latest!.id, kind)).then((r) => r.text()).catch(() => "Could not load the script.");
      setShown({ kind, text });
   };

   const file = `protorcd-${stage}`;
   const stale = latest && differs(config, latest.config);
   const image = cluster.image || record?.script_defaults?.images?.[stage] || "";

   return (
      <Stack gap="sm">
         <Text size="sm" c="dimmed">
            Run this step on the cluster yourself: Smart Labeler writes a script from the settings above, and you download
            it with curl. It pulls <Code>{image}</Code> once with Apptainer, checks the inputs, and runs.
         </Text>
         <SimpleGrid cols={{ base: 1, sm: 3 }}>
            <TextInput label="Slurm account" value={cluster.account} placeholder="e.g. abc123"
               onChange={(e) => set("account", e.currentTarget.value.trim())} />
            <TextInput label="Partition" value={cluster.partition} placeholder="cluster default"
               description={config.system.startsWith("expanse") ? "gpu-shared or gpu on Expanse" : undefined}
               onChange={(e) => set("partition", e.currentTarget.value.trim())} />
            <NumberInput label="GPUs per node" min={0} max={16} value={cluster.gpus}
               onChange={(v) => set("gpus", typeof v === "number" ? v : Number(v) || 0)} />
         </SimpleGrid>
         <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput label="Container image" value={cluster.image} placeholder={record?.script_defaults?.images?.[stage]}
               description="oras://, docker:// or https:// URI, or a .sif path on the cluster"
               onChange={(e) => set("image", e.currentTarget.value.trim())} />
            <TextInput label="Image cache" value={cluster.sif_dir}
               description="Where the pulled image is kept between runs"
               onChange={(e) => set("sif_dir", e.currentTarget.value.trim())} />
         </SimpleGrid>
         <TagsInput label="Modules to load" value={cluster.modules} onChange={(v) => set("modules", v)}
            placeholder="module load apptainer, then Enter"
            description="Run before anything else, to put apptainer (or singularity) on PATH" />
         <TagsInput label="Extra Slurm options" value={cluster.extra_options} onChange={(v) => set("extra_options", v)}
            placeholder="--qos=normal, then Enter" description="One flag each, e.g. --constraint=a100 or --mail-type=END" />

         {error && <Alert color="red" variant="light">{error}</Alert>}
         <Group justify="flex-end">
            <Button leftSection={<IconFileCode size={16} />} onClick={generate} loading={busy} disabled={disabled}>
               {latest ? "Generate new scripts" : "Generate scripts"}
            </Button>
         </Group>

         {latest && (
            <Paper withBorder radius="md" p="sm">
               <Stack gap="xs">
                  <Group justify="space-between">
                     <Text size="sm" fw={600}>Scripts from {new Date(latest.created).toLocaleString()}</Text>
                     {stale && <Badge color="orange" variant="light">Settings changed since; generate again</Badge>}
                  </Group>
                  <Tabs defaultValue="batch" keepMounted={false}>
                     <Tabs.List>
                        <Tabs.Tab value="batch" leftSection={<IconFileCode size={14} />}>Batch job (sbatch)</Tabs.Tab>
                        <Tabs.Tab value="interactive" leftSection={<IconTerminal2 size={14} />}>Interactive (live log)</Tabs.Tab>
                     </Tabs.List>
                     <Tabs.Panel value="batch" pt="xs">
                        <Stack gap={6}>
                           <Text size="xs" c="dimmed">On a login node, in the folder where you want the Slurm log:</Text>
                           <Command label="batch commands" lines={[
                              `curl -fsSL '${scriptUrl(latest.id, "sbatch")}' -o ${file}.sbatch`,
                              `sbatch ${file}.sbatch`,
                           ]} />
                           <Text size="xs" c="dimmed">Follow it (Slurm prints the job id):</Text>
                           <Command label="follow the log" lines={[`squeue -u $USER`, `tail -f ${file}-<job id>.log`]} />
                        </Stack>
                     </Tabs.Panel>
                     <Tabs.Panel value="interactive" pt="xs">
                        <Stack gap={6}>
                           <Text size="xs" c="dimmed">
                              From a login node: the script asks Slurm for a node with the resources above and the log streams in
                              your terminal. Already on a GPU node (salloc, OnDemand)? It runs right away.
                           </Text>
                           <Command label="interactive commands" lines={[
                              `curl -fsSL '${scriptUrl(latest.id, "interactive")}' -o ${file}.sh`,
                              `bash ${file}.sh`,
                           ]} />
                           <Text size="xs" c="dimmed">
                              Keep the terminal open until it finishes (or run it inside tmux or screen). <Code>bash {file}.sh --here</Code> runs
                              on the current machine without asking Slurm.
                           </Text>
                        </Stack>
                     </Tabs.Panel>
                  </Tabs>
                  <Group gap="md">
                     {(["sbatch", "interactive"] as const).map((kind) => (
                        <Group gap={6} key={kind}>
                           <Anchor size="xs" href={scriptUrl(latest.id, kind)} download={kind === "sbatch" ? `${file}.sbatch` : `${file}.sh`}>
                              <Group gap={4}><IconDownload size={12} />{kind === "sbatch" ? "Batch script" : "Interactive script"}</Group>
                           </Anchor>
                           <Anchor size="xs" component="button" type="button" onClick={() => view(kind)}>
                              <Group gap={4}><IconEye size={12} />{shown?.kind === kind ? "hide" : "view"}</Group>
                           </Anchor>
                        </Group>
                     ))}
                  </Group>
                  {shown && (
                     <Code block mah={360} style={{ overflow: "auto", fontSize: 11 }} aria-label="Script">{shown.text}</Code>
                  )}
                  <Text size="xs" c="dimmed">
                     Writes {latest.outputs.map((o) => <Code key={o}>{o}</Code>).reduce<React.ReactNode[]>((a, c, i) =>
                        i ? [...a, ", ", c] : [c], [])}, plus a log under the output directory's <Code>logs/</Code>.
                     {stage === "detect" && " The SAM3 checkpoint is gated: export HF_TOKEN=... first, unless `hf auth login` already saved a token."}
                  </Text>
                  {extra?.(latest)}
               </Stack>
            </Paper>
         )}
      </Stack>
   );
}
