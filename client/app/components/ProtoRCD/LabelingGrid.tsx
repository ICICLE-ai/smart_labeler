import {
   ActionIcon,
   Badge,
   Box,
   Button,
   Card,
   DEFAULT_THEME,
   Group,
   Kbd,
   Paper,
   Progress,
   SimpleGrid,
   Stack,
   Text,
   TextInput,
   Tooltip,
   UnstyledButton,
} from "@mantine/core";
import { IconCheck, IconEraser, IconPaint, IconPlus } from "@tabler/icons-react";
import { useEffect, useMemo, useState } from "react";
import type { Proposal } from "./api";
import type { ImageStore } from "./imageStore";
import { ProposalCrop } from "./ProposalCrop";
import type { BatchLabels, LabelClass } from "./useBatchLabels";

export type { LabelClass } from "./useBatchLabels";

const CLASS_COLORS = ["blue", "teal", "orange", "grape", "cyan", "lime", "pink", "indigo", "yellow", "red", "green", "violet"];
/** A class's Mantine colour: 12 hues, then the same hues in a dark shade, so 24 classes before a repeat. */
const classShade = (id: number): [string, number] =>
   id === 0 ? ["gray", 6] : [CLASS_COLORS[(id - 1) % CLASS_COLORS.length], Math.floor((id - 1) / CLASS_COLORS.length) % 2 ? 9 : 6];
export const classColor = (id: number) => {
   const [hue, shade] = classShade(id);
   return shade === 6 ? hue : `${hue}.${shade}`;
};
export const classHex = (id: number) => {
   const [hue, shade] = classShade(id);
   return DEFAULT_THEME.colors[hue][shade];
};

/** Classes in palette order, background first; from a triage taxonomy {"1": "deer", ...}. */
export const classesFromTaxonomy = (taxonomy: Record<string, string> | null | undefined): LabelClass[] => [
   { id: 0, name: "Background" },
   ...Object.entries(taxonomy ?? {})
      .map(([id, name]) => ({ id: Number(id), name }))
      .sort((a, b) => a.id - b.id),
];

/**
 * A box to add a class the reviewer did not plan for. The session's new class list
 * comes back from the triage service, and the new class is then made active.
 */
function AddClass({ classes, labeler, onAdd, compact }: {
   classes: LabelClass[];
   labeler: BatchLabels;
   onAdd: (name: string) => void;
   compact: boolean;
}) {
   const [name, setName] = useState("");
   const [waitingFor, setWaitingFor] = useState<string | null>(null);
   const [problem, setProblem] = useState<string | null>(null);
   const key = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();

   useEffect(() => {
      if (!waitingFor) return;
      const added = classes.find((c) => c.id !== 0 && key(c.name) === waitingFor);
      if (added) {
         labeler.setActive(added.id);
         setWaitingFor(null);
      }
   }, [classes, waitingFor, labeler]);

   const submit = () => {
      const clean = name.trim().replace(/\s+/g, " ");
      if (!clean) return;
      if (classes.some((c) => key(c.name) === key(clean))) return setProblem(`"${clean}" is already a class`);
      setProblem(null);
      setWaitingFor(key(clean));
      setName("");
      onAdd(clean);
   };

   return (
      <TextInput
         size="xs"
         w={compact ? 180 : undefined}
         placeholder="Add a class"
         aria-label="Add a class"
         maxLength={64}
         value={name}
         error={problem}
         onChange={(e) => {
            setName(e.currentTarget.value);
            setProblem(null);
         }}
         onKeyDown={(e) => {
            if (e.key === "Enter") submit();
         }}
         rightSection={
            <ActionIcon size="sm" variant="subtle" onClick={submit} disabled={!name.trim()} aria-label="Add class">
               <IconPlus size={14} />
            </ActionIcon>
         }
      />
   );
}

/** One button per class with its key; the active class is filled. */
export function ClassPalette({ classes, labeler, vertical = false, onAddClass }: {
   classes: LabelClass[];
   labeler: BatchLabels;
   vertical?: boolean;
   /** When set, the reviewer can add classes here. */
   onAddClass?: (name: string) => void;
}) {
   const buttons = classes.map((c) => (
      <Button
         key={c.id}
         size="xs"
         color={classColor(c.id)}
         variant={labeler.active === c.id ? "filled" : "light"}
         onClick={() => labeler.setActive(c.id)}
         rightSection={labeler.keys.has(c.id) ? <Kbd size="xs">{labeler.keys.get(c.id)!.toUpperCase()}</Kbd> : null}
         justify={vertical ? "space-between" : undefined}
         fullWidth={vertical}
      >
         {c.name}
      </Button>
   ));
   const add = onAddClass && <AddClass classes={classes} labeler={labeler} onAdd={onAddClass} compact={!vertical} />;
   return vertical
      ? <Stack gap={6}>{buttons}{add}</Stack>
      : <Group gap={6} wrap="wrap"><IconPaint size={16} />{buttons}{add}</Group>;
}

/** Labelled count, progress and the submit button for a batch. */
export function BatchProgress({ labeler, submitting, submitLabel, onSubmit }: {
   labeler: BatchLabels;
   submitting: boolean;
   submitLabel: string;
   onSubmit: (labels: Record<number, number>) => void;
}) {
   return (
      <Group justify="space-between" align="center">
         <Box style={{ flex: 1, minWidth: 80 }}>
            <Progress value={(100 * labeler.labelled) / Math.max(1, labeler.total)} size="sm" />
         </Box>
         <Text size="sm" c="dimmed" ta="right">
            {labeler.labelled} / {labeler.total} labelled
         </Text>
         <Button
            leftSection={<IconCheck size={16} />}
            onClick={() => onSubmit(labeler.labels)}
            disabled={!labeler.complete}
            loading={submitting}
         >
            {submitLabel}
         </Button>
      </Group>
   );
}

/** The batch as a grid of crops: fastest when most proposals are easy calls. */
export function LabelingGrid({
   proposals,
   classes,
   labeler,
   images,
   onSubmit,
   submitting,
   submitLabel,
   context,
   onAddClass,
}: {
   proposals: Proposal[];
   classes: LabelClass[];
   labeler: BatchLabels;
   images: ImageStore;
   onSubmit: (labels: Record<number, number>) => void;
   submitting: boolean;
   submitLabel: string;
   context: number;
   onAddClass?: (name: string) => void;
}) {
   const byId = useMemo(() => new Map(classes.map((c) => [c.id, c])), [classes]);

   return (
      <Stack gap="sm">
         <Paper withBorder p="sm" radius="md" style={{ position: "sticky", top: 0, zIndex: 2, background: "white" }}>
            <Stack gap="xs">
               <Group justify="space-between" wrap="wrap">
                  <ClassPalette classes={classes} labeler={labeler} onAddClass={onAddClass} />
                  <Group gap="xs">
                     <Tooltip label="Give every unlabelled proposal the Background label">
                        <Button size="xs" variant="default" onClick={() => labeler.fillRemaining(0)} disabled={labeler.complete}>
                           Rest are background
                        </Button>
                     </Tooltip>
                     <Button size="xs" variant="subtle" color="gray" leftSection={<IconEraser size={14} />}
                        onClick={labeler.clear} disabled={labeler.labelled === 0}>
                        Clear
                     </Button>
                  </Group>
               </Group>
               <BatchProgress labeler={labeler} submitting={submitting} submitLabel={submitLabel} onSubmit={onSubmit} />
            </Stack>
         </Paper>

         <SimpleGrid cols={{ base: 2, xs: 3, sm: 4, md: 5, lg: 6, xl: 8 }} spacing="sm">
            {proposals.map((p) => {
               const label = labeler.labels[p.proposal_id];
               const cls = label !== undefined ? byId.get(label) : undefined;
               return (
                  <UnstyledButton key={p.proposal_id} onClick={() => labeler.toggle(p.proposal_id)} disabled={submitting}>
                     <Card
                        withBorder
                        padding={6}
                        radius="md"
                        style={{
                           borderWidth: 2,
                           borderColor: cls ? classHex(cls.id) : undefined,
                        }}
                     >
                        <Stack gap={4} align="center">
                           <ProposalCrop proposal={p} images={images} context={context} />
                           <Group gap={4} justify="space-between" w="100%" wrap="nowrap">
                              <Text size="xs" c="dimmed" truncate title={p.file_name}>
                                 #{p.proposal_id}
                              </Text>
                              {cls ? (
                                 <Badge size="xs" color={classColor(cls.id)} variant="filled" maw={100}>
                                    {cls.name}
                                 </Badge>
                              ) : (
                                 <Badge size="xs" color="gray" variant="outline">unlabelled</Badge>
                              )}
                           </Group>
                        </Stack>
                     </Card>
                  </UnstyledButton>
               );
            })}
         </SimpleGrid>
      </Stack>
   );
}
