// Smart Labeler Local: where a ProtoRCD stage runs. Jobs read their data where it
// is (this computer or an SSH profile) and run on this computer or on a cluster
// over SSH, as a batch job (sbatch) or an interactive one (srun). Data on this
// computer can also go to a cluster: it is uploaded first and the results copied
// back. See server/local/jobs/dispatch.py.
import { Select, SimpleGrid, Text } from "@mantine/core";
import { useEffect, useMemo } from "react";
import { allowed_systems } from "~/utils/utils";
import type { Device, RunTarget } from "./api";

interface FormLike<T> {
   values: T;
   setFieldValue: (field: string, value: unknown) => unknown;
}

type Values = RunTarget & { system: string; device?: Device };

const LOCAL = "local";
const isSsh = (system?: string) => !!system && system.startsWith("ssh-");

export const runsOnCluster = (v: RunTarget) => isSsh(v.run_on);

const DEVICES: { value: Device; label: string }[] = [
   { value: "auto", label: "Automatic (GPU if there is one)" },
   { value: "cuda", label: "NVIDIA GPU (CUDA)" },
   { value: "mps", label: "Apple GPU (MPS)" },
   { value: "cpu", label: "CPU (slow)" },
];

export function RunTargetFields<T extends Values>({ form }: { form: FormLike<T> }) {
   const { system, run_on, execution } = form.values;
   const options = useMemo(() => {
      const clusters = allowed_systems.filter((s) => isSsh(s.value) && (system === LOCAL || system === s.value));
      return [
         ...(system === LOCAL ? [{ value: `${LOCAL}|`, label: "This computer" }] : []),
         ...clusters.flatMap((s) => {
            const name = s.label.replace(/ \(SSH\)$/, "");
            return [
               { value: `${s.value}|batch`, label: `${name}: batch job (sbatch)` },
               { value: `${s.value}|interactive`, label: `${name}: interactive (srun)` },
            ];
         }),
      ];
   }, [system]);

   const current = isSsh(run_on) ? `${run_on}|${execution?.mode ?? "batch"}` : `${LOCAL}|`;
   const choose = (value: string | null) => {
      const [target, mode] = (value ?? options[0]?.value ?? `${LOCAL}|`).split("|");
      form.setFieldValue("run_on", target);
      form.setFieldValue("execution", isSsh(target) ? { mode: mode || "batch" } : undefined);
   };

   // Keep the choice valid when the data location changes (data on a cluster runs there).
   useEffect(() => {
      if (!options.some((o) => o.value === current)) choose(options[0]?.value ?? null);
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [options, current]);

   return (
      <>
         <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Select label="Run on" data={options} value={current} onChange={choose} allowDeselect={false}
               description={isSsh(run_on)
                  ? execution?.mode === "interactive"
                     ? "Runs srun on the login node in a session the app keeps open"
                     : "Submitted with sbatch; runs when Slurm schedules it"
                  : "Runs here, one job at a time on the GPU"} />
            {!isSsh(run_on) && (
               <Select label="Device" data={DEVICES} value={form.values.device ?? "auto"} allowDeselect={false}
                  onChange={(v) => form.setFieldValue("device", v ?? "auto")} />
            )}
         </SimpleGrid>
         {system === LOCAL && isSsh(run_on) && (
            <Text size="xs" c="dimmed">
               The images and input files are uploaded to the cluster first (only what changed since the last
               upload), and the results are copied back into the output directory here.
            </Text>
         )}
      </>
   );
}
