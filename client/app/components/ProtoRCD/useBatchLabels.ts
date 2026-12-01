import { useCallback, useEffect, useMemo, useState } from "react";
import type { Proposal } from "./api";

/** Whether a key press is text entry, which shortcuts must leave alone (radios and checkboxes are not). */
export function isTyping(target: EventTarget | null): boolean {
   const el = target as HTMLElement | null;
   if (!el) return false;
   if (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT") return true;
   return el.tagName === "INPUT" && !["radio", "checkbox", "button", "submit", "range"].includes((el as HTMLInputElement).type);
}

export interface LabelClass {
   id: number;   // 0 = background
   name: string;
}

/** Letters never given to a class: N is "next unlabelled image", and O looks like background's 0. */
const RESERVED_KEYS = new Set(["n", "o"]);
const ALPHABET = "abcdefghijklmnopqrstuvwxyz";

/**
 * A key per class. Background is 0 and the first nine classes are 1-9; only when
 * the numbers run out does a class get a letter: the first letter of its name
 * that is still free, else any free letter (deer → d, dog → g). Classes are
 * assigned in id order, so a class added mid-session never moves an existing key.
 * Classes past the 9 numbers and 24 letters get no key.
 */
export function classKeys(classes: LabelClass[]): Map<number, string> {
   const keys = new Map<number, string>([[0, "0"]]);
   const used = new Set(RESERVED_KEYS);
   classes.filter((c) => c.id !== 0).forEach((c, index) => {
      if (index < 9) return keys.set(c.id, String(index + 1));
      const own = [...c.name.toLowerCase()].filter((ch) => ALPHABET.includes(ch));
      const key = [...own, ...ALPHABET].find((ch) => !used.has(ch));
      if (!key) return;
      used.add(key);
      keys.set(c.id, key);
   });
   return keys;
}

/**
 * Paint-style labels for one batch, shared by the image and crop views so a
 * reviewer can switch between them without losing work. Pick a class (or press
 * its key from `classKeys`: 0-9, then letters), then click proposals
 * to give them that class; clicking one that already has the active class
 * clears it. The batch is complete once every proposal has a label, because the
 * triage service rejects partial batches.
 */
export function useBatchLabels(batchKey: string, proposals: Proposal[], classes: LabelClass[]) {
   const [labels, setLabels] = useState<Record<number, number>>({});
   const [active, setActive] = useState<number>(classes[1]?.id ?? 0);

   useEffect(() => setLabels({}), [batchKey]);

   const keys = useMemo(() => classKeys(classes), [classes]);

   useEffect(() => {
      const byKey = new Map([...keys].map(([id, key]) => [key, id]));
      const onKey = (e: KeyboardEvent) => {
         if (isTyping(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
         const id = byKey.get(e.key.toLowerCase());
         if (id !== undefined) setActive(id);
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
   }, [keys]);

   const toggle = useCallback((pid: number) =>
      setLabels((prev) => {
         const next = { ...prev };
         if (next[pid] === active) delete next[pid];
         else next[pid] = active;
         return next;
      }), [active]);

   /** Give `classId` to every unlabelled proposal, or only to those in `only`. */
   const fillRemaining = useCallback((classId: number, only?: number[]) =>
      setLabels((prev) => {
         const next = { ...prev };
         (only ?? proposals.map((p) => p.proposal_id)).forEach((pid) => {
            if (next[pid] === undefined) next[pid] = classId;
         });
         return next;
      }), [proposals]);

   const clear = useCallback(() => setLabels({}), []);

   const labelled = proposals.filter((p) => labels[p.proposal_id] !== undefined).length;
   return {
      labels,
      active,
      setActive,
      keys,
      toggle,
      fillRemaining,
      clear,
      labelled,
      total: proposals.length,
      complete: labelled === proposals.length && proposals.length > 0,
   };
}

export type BatchLabels = ReturnType<typeof useBatchLabels>;
