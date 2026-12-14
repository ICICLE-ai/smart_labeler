// Smart Labeler Local's settings: which folders the app may use, the job
// environments on this computer, and the HPC clusters reached over SSH.
// Backed by /local/settings, /local/jobs-env and /local/ssh-profiles
// (server/local/settings_api.py, server/local/ssh/api.py).
import {
   ActionIcon,
   Alert,
   Badge,
   Button,
   Card,
   Code,
   Container,
   Group,
   Loader,
   Modal,
   NumberInput,
   PasswordInput,
   SegmentedControl,
   SimpleGrid,
   Stack,
   Switch,
   Table,
   TagsInput,
   Text,
   TextInput,
   Title,
   Tooltip,
} from "@mantine/core";
import {
   IconAlertCircle,
   IconCheck,
   IconFolder,
   IconKey,
   IconLock,
   IconPencil,
   IconPlugConnected,
   IconPlus,
   IconRefresh,
   IconServer,
   IconShieldCheck,
   IconTrash,
   IconX,
} from "@tabler/icons-react";
import { useCallback, useEffect, useState } from "react";
import { useCookies } from "react-cookie";
import { IndexAppShell } from "~/components/IndexAppShell";
import { getBaseURL, isLocalMode, refreshSystems } from "~/utils/utils";

// ── API ───────────────────────────────────────────────────────────────────────
interface ApiResult<T> {
   ok: boolean;
   status: number;
   data?: T;
   detail?: string;
   body?: any;
}

async function api<T>(token: string, path: string, method = "GET", body?: unknown): Promise<ApiResult<T>> {
   try {
      const res = await fetch(`${getBaseURL()}${path}`, {
         method,
         headers: { "Tapis-Token": token, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
         body: body !== undefined ? JSON.stringify(body) : undefined,
      });
      const json = await res.json().catch(() => null);
      return res.ok
         ? { ok: true, status: res.status, data: json as T }
         : { ok: false, status: res.status, detail: json?.description ?? json?.message ?? `HTTP ${res.status}`, body: json };
   } catch (e) {
      return { ok: false, status: 0, detail: e instanceof Error ? e.message : String(e) };
   }
}

interface LocalSettings {
   allowed_roots: string[];
   show_hidden: boolean;
   offline: boolean;
   detect_python: string;
   embed_python: string;
   dinov3_repo: string;
   dinov3_weights: string;
   gpu_slots: number;
   hf_token_set: boolean;
   data_dir: string;
   home: string;
   platform: string;
}

interface EnvProbe {
   configured: boolean;
   python_path?: string;
   python?: string;
   torch?: string;
   cuda?: boolean;
   cuda_devices?: string[];
   mps?: boolean;
   modules?: Record<string, boolean>;
   error?: string;
}

interface ClusterSettings {
   account: string;
   partition: string;
   gpus: number;
   extra_options: string[];
   modules: string[];
   image: string;
   sif_dir: string;
}

interface SshProfile {
   id: string;
   system: string;
   name: string;
   username: string;
   hostname: string;
   port: number;
   key_path: string;
   jump_host: string;
   scratch_dir: string;
   default_mode: "batch" | "interactive";
   cluster: ClusterSettings;
   send_hf_token: boolean;
   state: "connected" | "disconnected" | "locked";
}

const EMPTY_PROFILE: Omit<SshProfile, "id" | "system" | "state"> = {
   name: "",
   username: "",
   hostname: "",
   port: 22,
   key_path: "",
   jump_host: "",
   scratch_dir: "",
   default_mode: "batch",
   cluster: { account: "", partition: "", gpus: 1, extra_options: [], modules: [], image: "", sif_dir: "$HOME/.protorcd/images" },
   send_hf_token: false,
};

// ── Folders and jobs ──────────────────────────────────────────────────────────
function FoldersCard({ settings, token, onSaved }: { settings: LocalSettings; token: string; onSaved: (s: LocalSettings) => void }) {
   const [roots, setRoots] = useState(settings.allowed_roots);
   const [hidden, setHidden] = useState(settings.show_hidden);
   const [saving, setSaving] = useState(false);
   const [error, setError] = useState<string | null>(null);
   useEffect(() => {
      setRoots(settings.allowed_roots);
      setHidden(settings.show_hidden);
   }, [settings]);

   const save = async () => {
      setSaving(true);
      setError(null);
      const res = await api<LocalSettings>(token, "/local/settings", "PUT", { allowed_roots: roots, show_hidden: hidden });
      setSaving(false);
      if (res.ok && res.data) onSaved(res.data);
      else setError(res.detail ?? "Not saved.");
   };

   return (
      <Card withBorder radius="md" p="lg">
         <Stack gap="sm">
            <Group gap="xs"><IconFolder size={18} /><Title order={4}>Folders Smart Labeler may use</Title></Group>
            <Text size="sm" c="dimmed">
               The file browser, jobs and triage only read and write inside these folders. Add external drives or
               data disks here (full paths, e.g. <Code>/Volumes/Data</Code> or <Code>D:\Data</Code>).
            </Text>
            <TagsInput value={roots} onChange={setRoots} placeholder="Type a full path and press Enter" splitChars={[]} />
            <Switch label="Show hidden files (names starting with a dot)" checked={hidden}
               onChange={(e) => setHidden(e.currentTarget.checked)} />
            {error && <Alert color="red" icon={<IconAlertCircle size={16} />}>{error}</Alert>}
            <Group justify="flex-end">
               <Button onClick={save} loading={saving} disabled={!roots.length}>Save folders</Button>
            </Group>
         </Stack>
      </Card>
   );
}

function EnvLine({ stage, probe }: { stage: string; probe?: EnvProbe }) {
   if (!probe) return <Loader size="xs" />;
   if (!probe.configured) {
      return (
         <Text size="sm">
            <Badge color="gray" variant="light" mr="xs">{stage}</Badge>
            Not set up. Run <Code>smart-labeler setup-jobs</Code> in a terminal.
         </Text>
      );
   }
   const missing = Object.entries(probe.modules ?? {}).filter(([, ok]) => !ok).map(([m]) => m);
   const accel = probe.cuda ? `CUDA (${probe.cuda_devices?.join(", ")})` : probe.mps ? "Apple GPU (MPS)" : "CPU only";
   const ok = !probe.error && !missing.length;
   return (
      <Stack gap={2}>
         <Text size="sm">
            <Badge color={ok ? "teal" : "red"} variant="light" mr="xs">{stage}</Badge>
            {probe.error ? `Broken: ${probe.error}` : `Python ${probe.python}, torch ${probe.torch}, ${accel}`}
            {missing.length > 0 && ` — missing ${missing.join(", ")}`}
         </Text>
         <Text size="xs" c="dimmed" ff="monospace">{probe.python_path}</Text>
      </Stack>
   );
}

function JobsCard({ settings, token, onSaved }: { settings: LocalSettings; token: string; onSaved: (s: LocalSettings) => void }) {
   const [env, setEnv] = useState<Record<string, EnvProbe> | null>(null);
   const [weights, setWeights] = useState(settings.dinov3_weights);
   const [slots, setSlots] = useState<number>(settings.gpu_slots);
   const [offline, setOffline] = useState(settings.offline);
   const [saving, setSaving] = useState(false);
   const [error, setError] = useState<string | null>(null);

   const probe = useCallback(async (refresh = false) => {
      setEnv(null);
      const res = await api<Record<string, EnvProbe>>(token, `/local/jobs-env${refresh ? "?refresh=1" : ""}`);
      setEnv(res.ok && res.data ? res.data : { detect: { configured: false, error: res.detail }, embed: { configured: false, error: res.detail } });
   }, [token]);
   useEffect(() => { probe(); }, [probe]);
   useEffect(() => {
      setWeights(settings.dinov3_weights);
      setSlots(settings.gpu_slots);
      setOffline(settings.offline);
   }, [settings]);

   const save = async () => {
      setSaving(true);
      setError(null);
      const res = await api<LocalSettings>(token, "/local/settings", "PUT", { dinov3_weights: weights, gpu_slots: slots, offline });
      setSaving(false);
      if (res.ok && res.data) onSaved(res.data);
      else setError(res.detail ?? "Not saved.");
   };

   return (
      <Card withBorder radius="md" p="lg">
         <Stack gap="sm">
            <Group justify="space-between">
               <Group gap="xs"><IconServer size={18} /><Title order={4}>Jobs on this computer</Title></Group>
               <Tooltip label="Check again">
                  <ActionIcon variant="subtle" onClick={() => probe(true)}><IconRefresh size={16} /></ActionIcon>
               </Tooltip>
            </Group>
            <EnvLine stage="detect" probe={env?.detect} />
            <EnvLine stage="embed" probe={env?.embed} />
            <TextInput label="DINOv3 weights (.pth)" value={weights} onChange={(e) => setWeights(e.currentTarget.value)}
               placeholder="/path/to/dinov3_vith16plus_pretrain_lvd1689m.pth"
               description="Meta distributes these on request. Used by DINOv3 jobs on this computer that do not name their own." />
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
               <NumberInput label="Jobs at once" min={1} max={16} value={slots}
                  onChange={(v) => setSlots(typeof v === "number" ? v : 1)}
                  description="Jobs sharing one GPU run out of memory; keep 1 unless you have several GPUs." />
               <Switch mt="lg" label="Offline: jobs may not use the network" checked={offline}
                  onChange={(e) => setOffline(e.currentTarget.checked)}
                  description="Turned on by smart-labeler download-models once the models are cached." />
            </SimpleGrid>
            <Text size="sm">
               Hugging Face token (SAM3 is gated):{" "}
               {settings.hf_token_set
                  ? <Badge color="teal" variant="light">saved on this computer</Badge>
                  : <Badge color="orange" variant="light">not set (menu ⋮ → Access Key)</Badge>}
            </Text>
            {error && <Alert color="red" icon={<IconAlertCircle size={16} />}>{error}</Alert>}
            <Group justify="flex-end">
               <Button onClick={save} loading={saving}>Save</Button>
            </Group>
         </Stack>
      </Card>
   );
}

// ── SSH profiles ──────────────────────────────────────────────────────────────
function ProfileForm({ initial, onSubmit, onCancel }: {
   initial: Omit<SshProfile, "id" | "system" | "state">;
   onSubmit: (p: Omit<SshProfile, "id" | "system" | "state">) => Promise<string | null>;
   onCancel: () => void;
}) {
   const [p, setP] = useState(initial);
   const [error, setError] = useState<string | null>(null);
   const [saving, setSaving] = useState(false);
   const set = <K extends keyof typeof p>(k: K, v: (typeof p)[K]) => setP((prev) => ({ ...prev, [k]: v }));
   const setCluster = <K extends keyof ClusterSettings>(k: K, v: ClusterSettings[K]) =>
      setP((prev) => ({ ...prev, cluster: { ...prev.cluster, [k]: v } }));

   const submit = async () => {
      setSaving(true);
      setError(await onSubmit(p));
      setSaving(false);
   };

   return (
      <Stack gap="sm">
         <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput label="Name" required value={p.name} onChange={(e) => set("name", e.currentTarget.value)} placeholder="e.g. OSC Cardinal" />
            <TextInput label="Host name" required value={p.hostname} onChange={(e) => set("hostname", e.currentTarget.value.trim())}
               placeholder="cardinal.osc.edu" description="Or a Host alias from ~/.ssh/config" />
            <TextInput label="User name" required value={p.username} onChange={(e) => set("username", e.currentTarget.value.trim())} />
            <NumberInput label="Port" min={1} max={65535} value={p.port} onChange={(v) => set("port", typeof v === "number" ? v : 22)} />
         </SimpleGrid>
         <TextInput label="Private key file" value={p.key_path} onChange={(e) => set("key_path", e.currentTarget.value.trim())}
            placeholder="~/.ssh/id_ed25519"
            description="The path only; the key stays where it is. Leave empty to use ssh-agent. A passphrase is asked for when connecting and never stored." />
         <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput label="Jump host (optional)" value={p.jump_host} onChange={(e) => set("jump_host", e.currentTarget.value.trim())}
               placeholder="user@gateway.example.edu" />
            <TextInput label="Working folder on the cluster" value={p.scratch_dir} onChange={(e) => set("scratch_dir", e.currentTarget.value.trim())}
               placeholder="$HOME (default), or e.g. /fs/scratch/PAS1234/me" description="Uploads and job folders go under smart_labeler/ here" />
         </SimpleGrid>
         <Text size="sm" fw={600} mt="xs">Slurm and containers</Text>
         <SimpleGrid cols={{ base: 1, sm: 3 }}>
            <TextInput label="Account" value={p.cluster.account} onChange={(e) => setCluster("account", e.currentTarget.value.trim())} placeholder="PAS1234" />
            <TextInput label="Partition" value={p.cluster.partition} onChange={(e) => setCluster("partition", e.currentTarget.value.trim())} placeholder="cluster default" />
            <NumberInput label="GPUs per node" min={0} max={16} value={p.cluster.gpus} onChange={(v) => setCluster("gpus", typeof v === "number" ? v : 1)} />
         </SimpleGrid>
         <TagsInput label="Modules to load" value={p.cluster.modules} onChange={(v) => setCluster("modules", v)}
            placeholder="module load apptainer" splitChars={[]} description="Whole `module ...` commands, Enter after each" />
         <TagsInput label="Extra Slurm options" value={p.cluster.extra_options} onChange={(v) => setCluster("extra_options", v)}
            placeholder="--qos=normal" splitChars={[" "]} />
         <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <div>
               <Text size="sm" fw={500} mb={4}>Default way to run</Text>
               <SegmentedControl value={p.default_mode} onChange={(v) => set("default_mode", v as SshProfile["default_mode"])}
                  data={[{ value: "batch", label: "Batch (sbatch)" }, { value: "interactive", label: "Interactive (srun)" }]} />
            </div>
            <Switch mt="md" label="Send my Hugging Face token with jobs" checked={p.send_hf_token}
               onChange={(e) => set("send_hf_token", e.currentTarget.checked)}
               description="Needed for SAM3 unless the cluster already has your token cached. Slurm admins can see job environments." />
         </SimpleGrid>
         {error && <Alert color="red" icon={<IconAlertCircle size={16} />}>{error}</Alert>}
         <Group justify="flex-end">
            <Button variant="default" onClick={onCancel}>Cancel</Button>
            <Button onClick={submit} loading={saving} disabled={!p.name || !p.hostname || !p.username}>Save profile</Button>
         </Group>
      </Stack>
   );
}

type HostKey = { host: string; key_type: string; fingerprint: string };

function ProfilesCard({ token }: { token: string }) {
   const [profiles, setProfiles] = useState<SshProfile[] | null>(null);
   const [editing, setEditing] = useState<SshProfile | "new" | null>(null);
   const [busy, setBusy] = useState<string | null>(null);
   const [notice, setNotice] = useState<{ color: string; text: string } | null>(null);
   const [unlocking, setUnlocking] = useState<SshProfile | null>(null);
   const [passphrase, setPassphrase] = useState("");
   const [hostKey, setHostKey] = useState<{ profile: SshProfile; key: HostKey } | null>(null);

   const load = useCallback(async () => {
      const res = await api<SshProfile[]>(token, "/local/ssh-profiles");
      setProfiles(res.ok && res.data ? res.data : []);
   }, [token]);
   useEffect(() => { load(); }, [load]);

   /** Run an action; an unknown host key or a locked key opens the matching dialog. */
   const act = async (p: SshProfile, path: string, body?: unknown) => {
      setBusy(p.id);
      setNotice(null);
      const res = await api<any>(token, `/local/ssh-profiles/${p.id}${path}`, "POST", body);
      setBusy(null);
      if (res.status === 409 && res.body?.unknown_host_key) {
         setHostKey({ profile: p, key: res.body.unknown_host_key });
      } else if (res.status === 423) {
         setUnlocking(p);
      } else if (!res.ok) {
         setNotice({ color: "red", text: `${p.name}: ${res.detail}` });
      }
      await load();
      return res;
   };

   const test = async (p: SshProfile) => {
      const res = await act(p, "/test");
      if (res.ok) {
         const d = res.data;
         setNotice({
            color: d.slurm ? "teal" : "orange",
            text: `${p.name}: connected to ${d.host}. Slurm ${d.slurm ? "found" : "NOT found"}; ` +
               `container runtime ${d.container_runtime ?? "NOT found (load it with a module)"}; ` +
               `tmux ${d.tmux ? "available" : "not available (interactive jobs stop if the connection drops)"}.`,
         });
      }
   };

   const save = async (values: Omit<SshProfile, "id" | "system" | "state">) => {
      const res = editing === "new"
         ? await api<SshProfile>(token, "/local/ssh-profiles", "POST", values)
         : await api<SshProfile>(token, `/local/ssh-profiles/${(editing as SshProfile).id}`, "PUT", values);
      if (!res.ok) return res.detail ?? "Not saved.";
      setEditing(null);
      await Promise.all([load(), refreshSystems(token)]);
      return null;
   };

   const remove = async (p: SshProfile) => {
      if (!window.confirm(`Delete the profile "${p.name}"? Jobs already submitted keep running on the cluster.`)) return;
      await api(token, `/local/ssh-profiles/${p.id}`, "DELETE");
      await Promise.all([load(), refreshSystems(token)]);
   };

   const unlock = async () => {
      if (!unlocking) return;
      const p = unlocking;
      const res = await api<SshProfile>(token, `/local/ssh-profiles/${p.id}/unlock`, "POST", { passphrase });
      setPassphrase("");
      if (!res.ok) {
         setNotice({ color: "red", text: `${p.name}: ${res.detail}` });
         return;
      }
      setUnlocking(null);
      await test(p);
   };

   const trust = async () => {
      if (!hostKey) return;
      const { profile, key } = hostKey;
      setHostKey(null);
      const res = await act(profile, "/trust", { fingerprint: key.fingerprint });
      if (res.ok) await test(profile);
   };

   const stateBadge = (s: SshProfile["state"]) =>
      s === "connected" ? <Badge color="teal" variant="light">connected</Badge>
         : s === "locked" ? <Badge color="orange" variant="light" leftSection={<IconLock size={10} />}>key locked</Badge>
            : <Badge color="gray" variant="light">not connected</Badge>;

   return (
      <Card withBorder radius="md" p="lg">
         <Stack gap="sm">
            <Group justify="space-between">
               <Group gap="xs"><IconServer size={18} /><Title order={4}>HPC clusters (SSH)</Title></Group>
               <Button size="xs" leftSection={<IconPlus size={14} />} onClick={() => setEditing("new")}>Add cluster</Button>
            </Group>
            <Text size="sm" c="dimmed">
               Run jobs on a Slurm cluster you can log in to with an SSH key. Its files then appear as a data location,
               and jobs can use data there or upload it from this computer. Logins that need a password or a one-time
               code are not supported.
            </Text>
            {notice && (
               <Alert color={notice.color} withCloseButton onClose={() => setNotice(null)}
                  icon={notice.color === "red" ? <IconX size={16} /> : <IconCheck size={16} />}>{notice.text}</Alert>
            )}
            {profiles === null ? <Loader size="sm" /> : profiles.length === 0 ? (
               <Text size="sm" c="dimmed">No clusters yet.</Text>
            ) : (
               <Table verticalSpacing="xs">
                  <Table.Tbody>
                     {profiles.map((p) => (
                        <Table.Tr key={p.id}>
                           <Table.Td>
                              <Text fw={600} size="sm">{p.name}</Text>
                              <Text size="xs" c="dimmed" ff="monospace">{p.username}@{p.hostname}{p.port !== 22 ? `:${p.port}` : ""}</Text>
                           </Table.Td>
                           <Table.Td>{stateBadge(p.state)}</Table.Td>
                           <Table.Td>
                              <Group gap={4} justify="flex-end" wrap="nowrap">
                                 <Button size="xs" variant="light" leftSection={<IconPlugConnected size={14} />}
                                    loading={busy === p.id} onClick={() => test(p)}>Test</Button>
                                 {p.state === "locked" && (
                                    <Button size="xs" variant="light" color="orange" leftSection={<IconKey size={14} />}
                                       onClick={() => setUnlocking(p)}>Unlock</Button>
                                 )}
                                 <ActionIcon variant="subtle" onClick={() => setEditing(p)} aria-label="Edit"><IconPencil size={16} /></ActionIcon>
                                 <ActionIcon variant="subtle" color="red" onClick={() => remove(p)} aria-label="Delete"><IconTrash size={16} /></ActionIcon>
                              </Group>
                           </Table.Td>
                        </Table.Tr>
                     ))}
                  </Table.Tbody>
               </Table>
            )}
         </Stack>

         <Modal opened={editing !== null} onClose={() => setEditing(null)} size="lg"
            title={<Title order={4}>{editing === "new" ? "Add a cluster" : "Edit cluster"}</Title>}>
            {editing !== null && (
               <ProfileForm
                  initial={editing === "new" ? EMPTY_PROFILE : { ...EMPTY_PROFILE, ...editing, cluster: { ...EMPTY_PROFILE.cluster, ...editing.cluster } }}
                  onSubmit={save} onCancel={() => setEditing(null)} />
            )}
         </Modal>

         <Modal opened={unlocking !== null} onClose={() => { setUnlocking(null); setPassphrase(""); }}
            title={<Title order={4}>Unlock {unlocking?.name}</Title>}>
            <Stack gap="sm">
               <Text size="sm">
                  The key <Code>{unlocking?.key_path}</Code> is protected by a passphrase. It is used once to decrypt the key,
                  which then stays in memory until Smart Labeler stops. The passphrase is not stored.
               </Text>
               <PasswordInput label="Passphrase" value={passphrase} autoFocus
                  onChange={(e) => setPassphrase(e.currentTarget.value)} onKeyDown={(e) => { if (e.key === "Enter") unlock(); }} />
               <Group justify="flex-end"><Button onClick={unlock} leftSection={<IconKey size={16} />}>Unlock</Button></Group>
            </Stack>
         </Modal>

         <Modal opened={hostKey !== null} onClose={() => setHostKey(null)}
            title={<Title order={4}>Is this {hostKey?.key.host}?</Title>}>
            <Stack gap="sm">
               <Text size="sm">
                  Smart Labeler has not connected to this host before. Compare its fingerprint with the one your cluster
                  publishes (or that <Code>ssh</Code> showed you the first time) before trusting it:
               </Text>
               <Code block>{hostKey?.key.key_type}{"\n"}{hostKey?.key.fingerprint}</Code>
               <Group justify="flex-end">
                  <Button variant="default" onClick={() => setHostKey(null)}>Cancel</Button>
                  <Button color="teal" leftSection={<IconShieldCheck size={16} />} onClick={trust}>It matches; trust it</Button>
               </Group>
            </Stack>
         </Modal>
      </Card>
   );
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default function SettingsPage() {
   const [cookie] = useCookies(["tapis-token"]);
   const token: string = cookie["tapis-token"]?.["access_token"] ?? "";
   const [settings, setSettings] = useState<LocalSettings | null>(null);
   const [error, setError] = useState<string | null>(null);

   useEffect(() => {
      if (!token) return;
      api<LocalSettings>(token, "/local/settings").then((res) =>
         res.ok && res.data ? setSettings(res.data) : setError(res.detail ?? "Settings could not be loaded."));
   }, [token]);

   return (
      <IndexAppShell>
         <Container size="lg" mt="lg" mb="xl">
            <Stack gap="lg">
               <div>
                  <Title order={1}>Settings</Title>
                  {settings && <Text c="dimmed" size="sm">Data is kept in <Code>{settings.data_dir}</Code></Text>}
               </div>
               {!isLocalMode() && <Alert color="gray">These settings exist in Smart Labeler Local only.</Alert>}
               {!token && <Alert color="orange">Open Smart Labeler with the link the smart-labeler command printed.</Alert>}
               {error && <Alert color="red" icon={<IconAlertCircle size={16} />}>{error}</Alert>}
               {settings && (
                  <>
                     <FoldersCard settings={settings} token={token} onSaved={setSettings} />
                     <JobsCard settings={settings} token={token} onSaved={setSettings} />
                     <ProfilesCard token={token} />
                  </>
               )}
            </Stack>
         </Container>
      </IndexAppShell>
   );
}

export function clientLoader() {
   return null;
}
clientLoader.hydrate = true;
