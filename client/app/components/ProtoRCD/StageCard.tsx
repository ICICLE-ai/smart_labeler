import { Box, Group, Paper, Stack, Text, ThemeIcon } from "@mantine/core";
import type { ReactNode } from "react";
import classes from "./StageCard.module.css";

export const accordionClasses = { item: classes.accordionItem };

/**
 * One pipeline stage: a numbered header, an optional status strip (job status), the
 * form body, and a footer bar for the submit button. Fills its grid column, so the
 * footers of side-by-side stages line up.
 */
export function StageCard({ step, title, subtitle, actions, status, footer, children }: {
   step: number;
   title: string;
   subtitle: ReactNode;
   /** Top right of the header, e.g. the run-mode switch. */
   actions?: ReactNode;
   status?: ReactNode;
   footer?: ReactNode;
   children: ReactNode;
}) {
   return (
      <Paper withBorder radius="md" shadow="xs" className={classes.card}>
         <Group className={classes.header} justify="space-between" align="center" wrap="wrap" gap="sm">
            <Group gap="sm" wrap="nowrap" miw={0}>
               <ThemeIcon size={34} radius="xl" variant="light" fw={700}>{step}</ThemeIcon>
               <Stack gap={0} miw={0}>
                  <Text fw={700} size="lg" lh={1.25}>{title}</Text>
                  <Text size="xs" c="dimmed" truncate>{subtitle}</Text>
               </Stack>
            </Group>
            {actions}
         </Group>
         {status && <Box className={classes.status}>{status}</Box>}
         <Box className={classes.body}>{children}</Box>
         {footer && <Group className={classes.footer} justify="flex-end" gap="sm">{footer}</Group>}
      </Paper>
   );
}

/** A labelled group of fields inside a stage. */
export function FieldSection({ label, children }: { label: string; children: ReactNode }) {
   return (
      <Stack gap="xs">
         <Text size="xs" fw={700} tt="uppercase" c="dimmed" className={classes.sectionLabel}>{label}</Text>
         {children}
      </Stack>
   );
}
