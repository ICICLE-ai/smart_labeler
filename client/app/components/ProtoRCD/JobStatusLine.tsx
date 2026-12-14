import { ActionIcon, Badge, Button, Code, Group, Modal, ScrollArea, Text, Tooltip } from "@mantine/core";
import { IconFileText, IconPlayerStop, IconRefresh } from "@tabler/icons-react";
import { useState } from "react";
import { getBaseURL, isLocalMode, JobStatusDescriptions, type JobStatus } from "~/utils/utils";
import { jobStatusColor, TERMINAL } from "./useJobStatus";

/**
 * A job's id and status, with refresh and its log. In Smart Labeler Local a job that
 * is still going can be cancelled from here (`pipeId` is needed for that).
 */
export function JobStatusLine({
   jobId,
   status,
   message,
   loading,
   onRefresh,
   token,
   pipeId,
}: {
   jobId: string | null;
   status: string | null;
   message?: string | null;
   loading: boolean;
   onRefresh: () => void;
   token: string;
   pipeId?: string;
}) {
   const [log, setLog] = useState<string | null>(null);
   const [cancelling, setCancelling] = useState(false);
   const local = isLocalMode();

   if (!jobId) {
      return <Badge color="gray" variant="light">Not submitted</Badge>;
   }

   const openLog = async () => {
      try {
         // Locally the log can be long and is re-read often: fetch its end only.
         const tail = local ? "?tail=2000" : "";
         const res = await fetch(`${getBaseURL()}/download_job_logs/${jobId}${tail}`, { headers: { "Tapis-Token": token } });
         setLog(res.ok ? await res.text() : `The log is not available yet (HTTP ${res.status}).`);
      } catch (e) {
         setLog(`The log could not be fetched: ${e instanceof Error ? e.message : e}`);
      }
   };

   const cancel = async () => {
      if (!pipeId || !window.confirm("Stop this job? Its partial output stays where it is.")) return;
      setCancelling(true);
      try {
         const res = await fetch(`${getBaseURL()}/cancel-job/${pipeId}/${jobId}`, { headers: { "Tapis-Token": token } });
         if (!res.ok) {
            const body = await res.json().catch(() => null);
            alert(body?.description ?? `The job could not be cancelled (HTTP ${res.status}).`);
         }
      } finally {
         setCancelling(false);
         onRefresh();
      }
   };

   return (
      <>
         <Group gap="xs" wrap="nowrap">
            <Tooltip label={(status && JobStatusDescriptions[status as JobStatus]) || message || "Status unknown"}>
               <Badge color={jobStatusColor(status)} variant="light">{status ?? "UNKNOWN"}</Badge>
            </Tooltip>
            <Text size="xs" c="dimmed" ff="monospace" truncate maw={220} title={jobId}>{jobId}</Text>
            <Tooltip label="Refresh status">
               <ActionIcon size="sm" variant="subtle" onClick={onRefresh} loading={loading}>
                  <IconRefresh size={14} />
               </ActionIcon>
            </Tooltip>
            <Tooltip label="View job log">
               <ActionIcon size="sm" variant="subtle" onClick={openLog}>
                  <IconFileText size={14} />
               </ActionIcon>
            </Tooltip>
            {local && pipeId && status && !TERMINAL.has(status) && (
               <Tooltip label="Cancel this job">
                  <ActionIcon size="sm" variant="subtle" color="red" onClick={cancel} loading={cancelling}>
                     <IconPlayerStop size={14} />
                  </ActionIcon>
               </Tooltip>
            )}
         </Group>
         <Modal opened={log !== null} onClose={() => setLog(null)} title={local ? "Job log" : "tapisjob.out"} size="xl">
            {local && (
               <Group justify="flex-end" mb="xs">
                  <Button size="xs" variant="light" leftSection={<IconRefresh size={14} />} onClick={openLog}>
                     Reload
                  </Button>
               </Group>
            )}
            <ScrollArea h="60vh">
               <Code block>{log}</Code>
            </ScrollArea>
         </Modal>
      </>
   );
}
