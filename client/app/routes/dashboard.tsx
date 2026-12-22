import {
  Anchor,
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Container,
  Group,
  Loader,
  Modal,
  Progress,
  Radio,
  Select,
  SimpleGrid,
  Stack,
  Tabs,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconPhoto, IconVideo, IconSearch, IconAlertCircle, IconEdit, IconInfoCircle, IconPlus, IconRocket, IconTrash, IconUpload, IconX, IconCheck, IconFile, IconUsers } from "@tabler/icons-react";
import { useLoaderData, useNavigate } from "@remix-run/react";
import { Formik } from "formik";
import { useEffect, useRef, useState } from "react";
import { useCookies } from "react-cookie";
import FormikTapisFileWrapper from "~/components/FileExplorer/FormikTapisFileWrapper";
import { IndexAppShell } from "~/components/IndexAppShell";
import { useAppConfig } from "~/context/AppConfigContext";
import { DeleteData, fetchAndReturnData, SubmitData, TYPE, allowed_systems, DEFAULT_SYSTEM, DETECTION_TYPES, isDetectionType, isLocalMode } from "~/utils/utils";

type Pipeline = {
  pid: string;
  name?: string;
  description?: string;
  slurm_account?: string;
  reservation?: string;
  is_demo?: boolean;
  type?: string;
};

type FileUploadState = { progress: number; status: "idle" | "uploading" | "done" | "error" };

/**
 * Shared allocation account. This is a community allocation, not a private one:
 * anyone using it lands on the same Expanse (SDSC) project, so data uploaded
 * under it is visible to other users of the service. Made explicit in the UI
 * because people were uploading data without realising that.
 */
const COMMUNITY_SLURM_ACCOUNT = "uot260";
const ALLOCATION_CONTACT_NAME = "Hari Subramoni";
const ALLOCATION_CONTACT_EMAIL = "subramoni.1@osu.edu";

export default function DashBoardPage() {
  const loaded = useLoaderData<Pipeline[]>();
  const [pipelines, setPipelines] = useState<Pipeline[]>(loaded ?? []);
  const [loadingPipelines, setLoadingPipelines] = useState(!loaded || loaded.length === 0);
  /** null = fine. "auth" = the session expired; "other" = the backend could not be read. */
  const [pipelinesError, setPipelinesError] = useState<null | "auth" | "other">(null);
  const [cookie] = useCookies(["tapis-token"]);
  const navigate = useNavigate();
  const { tapisBaseUrl, annotatorType } = useAppConfig();

  const token = cookie["tapis-token"]?.["access_token"] ?? "";
  const activeType = (annotatorType?.toUpperCase() ?? null) as TYPE | null;
  // Smart Labeler Local runs ProtoRCD pipelines only, with no shared Slurm allocation.
  const local = isLocalMode();

  /**
   * A SEGMENTATION deployment covers image *and* video segmentation.
   *
   * They share a frontend rather than getting one deployment each: the two
   * differ only in which workspace a pipeline opens into, and the pipeline's own
   * `type` already carries that. So this instance lists both kinds, offers both
   * when creating, and routes each to its own flow.
   */
  const isSegmentationFamily = activeType === TYPE.SEGMENTATION;
  const typeLabel =
    activeType === TYPE.DETECTION ? "Detection" :
    activeType === TYPE.SEGMENTATION ? "Segmentation" :
    activeType === TYPE.VIDEO_SEGMENTATION ? "Video Segmentation & Tracking" :
    activeType === TYPE.PROTORCD ? "ProtoRCD" :
    "Annotation";

  const fetchPipelines = (silent = false) => {
    if (!token) {
      if (!silent) setLoadingPipelines(false);
      return;
    }
    if (!silent) setLoadingPipelines(true);
    setPipelinesError(null);
    // The status is captured so an expired session can be named as such rather
    // than reported as a network problem.
    let status: number | null = null;
    fetchAndReturnData("/pipes", token, { onStatus: (s) => { status = s; } })
      .then((res) => {
        if (res) setPipelines(res);
        else setPipelinesError(status === 401 || status === 403 ? "auth" : "other");
      })
      .catch(() => setPipelinesError("other"))
      .finally(() => setLoadingPipelines(false));
  };

  useEffect(() => {
    fetchPipelines();
  }, [token]);

  const [createOpen, setCreateOpen] = useState(false);
  const [createName, setCreateName] = useState("");
  const [createDesc, setCreateDesc] = useState("");
  const [createSlurm, setCreateSlurm] = useState(COMMUNITY_SLURM_ACCOUNT);
  const [createReservation, setCreateReservation] = useState("");
  const [createType, setCreateType] = useState<TYPE>(TYPE.DETECTION);
  const [creating, setCreating] = useState(false);

  const [renameId, setRenameId] = useState<string | null>(null);
  const [renameName, setRenameName] = useState("");
  const [renameSlurm, setRenameSlurm] = useState("");
  const [renameReservation, setRenameReservation] = useState("");
  const [renameDesc, setRenameDesc] = useState("");
  const [renaming, setRenaming] = useState(false);

  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [createdPipeId, setCreatedPipeId] = useState<string | null>(null);

  // Upload state
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadSystem, setUploadSystem] = useState<string>(DEFAULT_SYSTEM);
  const [uploadItems, setUploadItems] = useState<{ file: File; relativePath: string }[]>([]);
  const [uploadStates, setUploadStates] = useState<Record<string, FileUploadState>>({});
  const [isUploading, setIsUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState<"success" | "partial" | "error" | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dirInputRef = useRef<HTMLInputElement>(null);
  const uploadFormRef = useRef<any>(null);

  useEffect(() => {
    if (createdPipeId) {
      navigate(goRoute({ pid: createdPipeId, type: createType }));
    }
  }, [createdPipeId]);

  // --- Upload helpers ---
  const addFiles = (incoming: FileList | File[], isDir = false) => {
    const next = Array.from(incoming).map((f: File) => ({
      file: f,
      relativePath: isDir && (f as any).webkitRelativePath ? (f as any).webkitRelativePath : f.name,
    }));
    setUploadItems((prev) => {
      const keys = new Set(prev.map((i) => i.relativePath));
      return [...prev, ...next.filter((i) => !keys.has(i.relativePath))];
    });
  };

  const removeUploadFile = (relativePath: string) => {
    setUploadItems((prev) => prev.filter((i) => i.relativePath !== relativePath));
    setUploadStates((prev) => { const s = { ...prev }; delete s[relativePath]; return s; });
  };

  const uploadSingleFile = ({ file, relativePath }: { file: File; relativePath: string }): Promise<void> =>
    new Promise((resolve, reject) => {
      const destPath = uploadFormRef.current?.values?.destPath?.trim().replace(/^\/+/, "").replace(/\/+$/, "") ?? "";
      const url = `${tapisBaseUrl}/v3/files/ops/${uploadSystem}/${destPath}/${relativePath}`;
      const xhr = new XMLHttpRequest();
      const fd = new FormData();
      fd.append("file", file);

      setUploadStates((p) => ({ ...p, [relativePath]: { progress: 0, status: "uploading" } }));

      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) {
          const pct = Math.round((e.loaded * 100) / e.total);
          setUploadStates((p) => ({ ...p, [relativePath]: { progress: pct, status: "uploading" } }));
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          setUploadStates((p) => ({ ...p, [relativePath]: { progress: 100, status: "done" } }));
          resolve();
        } else {
          setUploadStates((p) => ({ ...p, [relativePath]: { progress: 0, status: "error" } }));
          reject(new Error(`HTTP ${xhr.status}`));
        }
      };
      xhr.onerror = () => {
        setUploadStates((p) => ({ ...p, [relativePath]: { progress: 0, status: "error" } }));
        reject(new Error("Network error"));
      };

      xhr.open("POST", url);
      xhr.setRequestHeader("X-Tapis-Token", token);
      xhr.send(fd);
    });

  const handleUpload = async () => {
    const destPath = uploadFormRef.current?.values?.destPath?.trim() ?? "";
    const pending = uploadItems.filter(i => uploadStates[i.relativePath]?.status !== "done");
    if (!pending.length || !uploadSystem || !destPath) return;
    setIsUploading(true);
    setUploadResult(null);
    const results = await Promise.allSettled(pending.map(uploadSingleFile));
    setIsUploading(false);
    const succeeded = results.filter((r) => r.status === "fulfilled").length;
    const failed = results.filter((r) => r.status === "rejected").length;
    if (failed === 0) setUploadResult("success");
    else if (succeeded === 0) setUploadResult("error");
    else setUploadResult("partial");
  };

  const openUpload = () => {
    setUploadItems([]);
    setUploadStates({});
    setUploadResult(null);
    setUploadSystem(DEFAULT_SYSTEM);
    uploadFormRef.current?.resetForm?.();
    setUploadOpen(true);
  };

  const openCreate = () => {
    setCreateName("");
    setCreateDesc("");
    setCreateSlurm(COMMUNITY_SLURM_ACCOUNT);
    setCreateReservation("");
    setCreateType(activeType ?? TYPE.DETECTION);
    setCreateOpen(true);
  };

  const handleCreate = async () => {
    if (!createName.trim()) return;
    setCreating(true);
    let pipeId: string | null = null;
    try {
      const res = await SubmitData(`/pipe/create`, {
        name: createName.trim(),
        slurmaccount: local ? "" : createSlurm.trim() || COMMUNITY_SLURM_ACCOUNT,
        reservation: local ? "" : createReservation.trim(),
        description: createDesc.trim(),
        type: createType,
      }, token);
      pipeId = res?.id != null ? String(res.id) : null;
    } finally {
      setCreating(false);
      setCreateOpen(false);
      if (pipeId) {
        setCreatedPipeId(pipeId);
      } else {
        fetchPipelines(true);
      }
    }
  };

  const openRename = (p: Pipeline) => {
    setRenameId(p.pid);
    setRenameName(p.name ?? "");
    setRenameSlurm(p.slurm_account || COMMUNITY_SLURM_ACCOUNT);
    setRenameReservation(p.reservation ?? "");
    setRenameDesc(p.description ?? "");
  };

  const handleRename = async (pid: string) => {
    if (!renameId || !renameName.trim()) return;
    setRenaming(true);
    try {
      await SubmitData(`/pipe/update/${pid}`, {
        name: renameName.trim(),
        slurmaccount: renameSlurm.trim(),
        reservation: renameReservation.trim(),
        description: renameDesc.trim(),
      }, token, "PUT");
    } finally {
      setRenaming(false);
      setRenameId(null);
      fetchPipelines(true);
    }
  };

  const handleDelete = async (pid: string) => {
    setDeletingId(pid);
    setDeleteError(null);
    try {
      const result = await DeleteData(`/pipe/delete/${pid}`, token);
      if (!result.ok) {
        // The result used to be discarded, so a refused delete just quietly
        // reappeared in the refreshed list with no explanation.
        setDeleteError(
          result.detail?.trim() ||
            (result.status
              ? `The pipeline could not be deleted (error ${result.status}).`
              : "The pipeline could not be deleted — the server could not be reached.")
        );
      }
    } finally {
      setDeletingId(null);
      fetchPipelines(true);
    }
  };

  function goRoute(p: Pipeline) {
    const type = p.type ?? activeType;
    if (type === TYPE.SEGMENTATION) return `/annotation/image-annotator/${p.pid}`;
    if (type === TYPE.VIDEO_SEGMENTATION) return `/video-segmentation/${p.pid}`;
    if (type === TYPE.PROTORCD) return `/protorcd/configure/${p.pid}`;
    return `/object-detection/image-annotator/${p.pid}`;
  }

  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const q = search.trim().toLowerCase();

  const userPipelines = pipelines.filter((p) => !p.is_demo);
  const detectionPipelines = userPipelines.filter((p) => !p.type || isDetectionType(p.type));
  const segmentationPipelines = userPipelines.filter((p) => p.type === TYPE.SEGMENTATION);
  const videoPipelines = userPipelines.filter((p) => p.type === TYPE.VIDEO_SEGMENTATION);
  const allDemoPipelines = pipelines.filter((p) => p.is_demo);
  const typesInScope: (string | undefined)[] = isSegmentationFamily
    ? [TYPE.SEGMENTATION, TYPE.VIDEO_SEGMENTATION]
    : activeType === TYPE.DETECTION
      ? DETECTION_TYPES
      : activeType
        ? [activeType]
        : [];
  const demoPipelines = activeType
    ? allDemoPipelines.filter((p) => !p.type || typesInScope.includes(p.type))
    : allDemoPipelines;

  const filterBySearch = (list: Pipeline[]) =>
    q ? list.filter((p) => (p.name ?? "").toLowerCase().includes(q) || String(p.pid).includes(q)) : list;

  const activePipelines =
    activeType === TYPE.SEGMENTATION ? segmentationPipelines :
    activeType === TYPE.VIDEO_SEGMENTATION ? videoPipelines :
    detectionPipelines;
  const emptyLabel =
    activeType === TYPE.SEGMENTATION ? "No segmentation pipelines yet." :
    activeType === TYPE.VIDEO_SEGMENTATION ? "No video pipelines yet." :
    "No detection pipelines yet.";

  if (loadingPipelines) {
    return (
      <IndexAppShell>
        <Center h="60vh">
          <Loader size="lg" />
        </Center>
      </IndexAppShell>
    );
  }

  return (
    <IndexAppShell>
      <Container size="lg" mt="lg" mb="xl">
        {/* Header */}
        <Group justify="space-between" align="flex-end" mb="xl">
          <div>
            <Title order={1}>Pipelines</Title>
            <Text c="dimmed" mt={4}>
              Manage your {typeLabel} Pipelines
            </Text>
          </div>
          <Group gap="sm">
            <Button
              leftSection={<IconUpload size={16} />}
              onClick={openUpload}
              size="md"
              variant="light"
            >
              Upload Data
            </Button>
            <Button
              leftSection={<IconPlus size={16} />}
              onClick={openCreate}
              size="md"
            >
              New Pipeline
            </Button>
          </Group>
        </Group>

        {/* Getting started guidance */}
        <Alert icon={<IconInfoCircle size={16} />} color="blue" variant="light" mb="lg">
          <Text size="sm" fw={500} mb={4}>Getting started</Text>
          <Text size="sm" c="dimmed">
            • Explore a <strong>demo pipeline</strong> (shown below) to try out the annotation workflow without any setup.
          </Text>
          <Text size="sm" c="dimmed">
            • Ready to annotate your own data? Click <strong>New Pipeline</strong> to create a pipeline.
          </Text>
          <Text size="sm" c="dimmed">
            {local
              ? <>• Pick images anywhere in the folders Smart Labeler may use (see <strong>Settings</strong>); jobs run on this computer or on an HPC cluster you add there.</>
              : <>• If your images are not yet on any cluster, use <strong>Upload Data</strong> to transfer files from your local machine to a Tapis storage system first.</>}
          </Text>
        </Alert>

        {deleteError && (
          <Alert
            icon={<IconAlertCircle size={16} />}
            color="red"
            variant="light"
            mb="md"
            title="Pipeline not deleted"
            withCloseButton
            onClose={() => setDeleteError(null)}
          >
            <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{deleteError}</Text>
          </Alert>
        )}

        {pipelinesError ? (
          pipelinesError === "auth" ? (
          <Alert color="orange" variant="light" mb="md" title="Your session has expired">
            <Text size="sm" mb="sm">
              {local
                ? "This browser tab is not signed in to Smart Labeler. Open the link the smart-labeler command printed in your terminal (run it again to see the link); nothing has been lost."
                : "Tapis no longer accepts your sign-in, so your pipelines cannot be listed. Sign in again and they will come back — nothing has been lost. Any tracking job you started is still running on the server, and your annotation work is saved in this browser."}
            </Text>
            <Button size="xs" variant="light" color="orange" onClick={() => window.location.reload()}>
              Reload to sign in
            </Button>
          </Alert>
          ) : (
          <Alert color="red" variant="light" mb="md" title="Failed to load pipelines">
            <Text size="sm" mb="sm">
              Could not fetch your pipelines. This can happen if the server is warming up or there was a network error.
            </Text>
            <Button size="xs" variant="light" color="red" onClick={() => fetchPipelines()}>
              Retry
            </Button>
          </Alert>
          )
        ) : isSegmentationFamily ? (
          // A segmentation deployment holds both kinds of pipeline, so they are
          // split by the medium they annotate rather than listed together —
          // the two open into different workspaces and are not interchangeable.
          <>
            <TextInput
              leftSection={<IconSearch size={14} />}
              placeholder="Search pipelines by name or ID…"
              value={search}
              onChange={(e) => setSearch(e.currentTarget.value)}
              mb="md"
              style={{ maxWidth: 340 }}
            />
            <Tabs defaultValue="images" keepMounted={false}>
              <Tabs.List mb="md">
                <Tabs.Tab
                  value="images"
                  leftSection={<IconPhoto size={15} />}
                  rightSection={<Badge size="xs" variant="light">{segmentationPipelines.length}</Badge>}
                >
                  Images
                </Tabs.Tab>
                <Tabs.Tab
                  value="videos"
                  leftSection={<IconVideo size={15} />}
                  rightSection={<Badge size="xs" variant="light">{videoPipelines.length}</Badge>}
                >
                  Videos
                </Tabs.Tab>
              </Tabs.List>

              {([
                ["images", segmentationPipelines, "No image segmentation pipelines yet."],
                ["videos", videoPipelines, "No video segmentation pipelines yet."],
              ] as const).map(([value, list, empty]) => (
                <Tabs.Panel value={value} key={value}>
                  {filterBySearch(list).length === 0 ? (
                    <Card withBorder radius="md" p="xl" ta="center">
                      <Text c="dimmed" size="lg">{q ? "No matching pipelines." : empty}</Text>
                      {!q && (
                        <Button leftSection={<IconPlus size={16} />} mt="md" onClick={openCreate}>
                          New Pipeline
                        </Button>
                      )}
                    </Card>
                  ) : (
                    <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                      {filterBySearch(list).map((p) => (
                        <PipelineCard
                          key={p.pid}
                          pipeline={p}
                          onGo={() => navigate(goRoute(p))}
                          onRename={() => openRename(p)}
                          onDelete={() => handleDelete(p.pid)}
                          deleting={deletingId === p.pid}
                        />
                      ))}
                    </SimpleGrid>
                  )}
                </Tabs.Panel>
              ))}
            </Tabs>

            {demoPipelines.length > 0 && (
              <>
                <Text fw={500} size="sm" c="dimmed" mt="xl" mb="sm">Demo Pipelines</Text>
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                  {filterBySearch(demoPipelines).map((p) => (
                    <PipelineCard
                      key={p.pid}
                      pipeline={p}
                      onGo={() => navigate(goRoute(p))}
                      onRename={() => openRename(p)}
                      onDelete={() => handleDelete(p.pid)}
                      deleting={deletingId === p.pid}
                      readOnly
                    />
                  ))}
                </SimpleGrid>
              </>
            )}
          </>
        ) : activeType ? (
          // Single-type mode: flat list filtered to the configured annotator type
          <>
            <TextInput
              leftSection={<IconSearch size={14} />}
              placeholder="Search pipelines by name or ID…"
              value={search}
              onChange={(e) => setSearch(e.currentTarget.value)}
              mb="md"
              style={{ maxWidth: 340 }}
            />
            {filterBySearch(activePipelines).length === 0 ? (
              <Card withBorder radius="md" p="xl" ta="center">
                <Text c="dimmed" size="lg">{q ? "No matching pipelines." : emptyLabel}</Text>
                {!q && (
                  <Button leftSection={<IconPlus size={16} />} mt="md" onClick={openCreate}>New Pipeline</Button>
                )}
              </Card>
            ) : (
              <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                {filterBySearch(activePipelines).map((p) => (
                  <PipelineCard
                    key={p.pid}
                    pipeline={p}
                    onGo={() => navigate(goRoute(p))}
                    onRename={() => openRename(p)}
                    onDelete={() => handleDelete(p.pid)}
                    deleting={deletingId === p.pid}
                  />
                ))}
              </SimpleGrid>
            )}
            {demoPipelines.length > 0 && (
              <>
                <Text fw={500} size="sm" c="dimmed" mt="xl" mb="sm">Demo Pipelines</Text>
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                  {filterBySearch(demoPipelines).map((p) => (
                    <PipelineCard
                      key={p.pid}
                      pipeline={p}
                      onGo={() => navigate(goRoute(p))}
                      onRename={() => openRename(p)}
                      onDelete={() => handleDelete(p.pid)}
                      deleting={deletingId === p.pid}
                      readOnly
                    />
                  ))}
                </SimpleGrid>
              </>
            )}
          </>
        ) : (
          // Multi-type mode: tabbed view
          <Tabs defaultValue="detection" keepMounted={false}>
            <Tabs.List mb="md">
              <Tabs.Tab value="detection" rightSection={<Badge size="xs" variant="light">{detectionPipelines.length}</Badge>}>
                Detection
              </Tabs.Tab>
              <Tabs.Tab value="segmentation" rightSection={<Badge size="xs" variant="light">{segmentationPipelines.length}</Badge>}>
                Segmentation
              </Tabs.Tab>
              <Tabs.Tab value="video" rightSection={<Badge size="xs" variant="light">{videoPipelines.length}</Badge>}>
                Video
              </Tabs.Tab>
              {demoPipelines.length > 0 && (
                <Tabs.Tab value="demo" rightSection={<Badge size="xs" variant="light" color="gray">{demoPipelines.length}</Badge>}>
                  Demo
                </Tabs.Tab>
              )}
            </Tabs.List>

            <TextInput
              leftSection={<IconSearch size={14} />}
              placeholder="Search pipelines by name or ID…"
              value={search}
              onChange={(e) => setSearch(e.currentTarget.value)}
              mb="md"
              style={{ maxWidth: 340 }}
            />

            <Tabs.Panel value="detection">
              {filterBySearch(detectionPipelines).length === 0 ? (
                <Card withBorder radius="md" p="xl" ta="center">
                  <Text c="dimmed" size="lg">{q ? "No matching pipelines." : "No detection pipelines yet."}</Text>
                  {!q && (
                    <Button leftSection={<IconPlus size={16} />} mt="md" onClick={openCreate}>New Pipeline</Button>
                  )}
                </Card>
              ) : (
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                  {filterBySearch(detectionPipelines).map((p) => (
                    <PipelineCard
                      key={p.pid}
                      pipeline={p}
                      onGo={() => navigate(goRoute(p))}
                      onRename={() => openRename(p)}
                      onDelete={() => handleDelete(p.pid)}
                      deleting={deletingId === p.pid}
                    />
                  ))}
                </SimpleGrid>
              )}
            </Tabs.Panel>

            <Tabs.Panel value="segmentation">
              {filterBySearch(segmentationPipelines).length === 0 ? (
                <Card withBorder radius="md" p="xl" ta="center">
                  <Text c="dimmed" size="lg">{q ? "No matching pipelines." : "No segmentation pipelines yet."}</Text>
                  {!q && (
                    <Button leftSection={<IconPlus size={16} />} mt="md" onClick={openCreate}>New Pipeline</Button>
                  )}
                </Card>
              ) : (
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                  {filterBySearch(segmentationPipelines).map((p) => (
                    <PipelineCard
                      key={p.pid}
                      pipeline={p}
                      onGo={() => navigate(`/annotation/image-annotator/${p.pid}`)}
                      onRename={() => openRename(p)}
                      onDelete={() => handleDelete(p.pid)}
                      deleting={deletingId === p.pid}
                    />
                  ))}
                </SimpleGrid>
              )}
            </Tabs.Panel>

            <Tabs.Panel value="video">
              {filterBySearch(videoPipelines).length === 0 ? (
                <Card withBorder radius="md" p="xl" ta="center">
                  <Text c="dimmed" size="lg">{q ? "No matching pipelines." : "No video pipelines yet."}</Text>
                  {!q && (
                    <Button leftSection={<IconPlus size={16} />} mt="md" onClick={openCreate}>New Pipeline</Button>
                  )}
                </Card>
              ) : (
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                  {filterBySearch(videoPipelines).map((p) => (
                    <PipelineCard
                      key={p.pid}
                      pipeline={p}
                      onGo={() => navigate(`/video-segmentation/${p.pid}`)}
                      onRename={() => openRename(p)}
                      onDelete={() => handleDelete(p.pid)}
                      deleting={deletingId === p.pid}
                    />
                  ))}
                </SimpleGrid>
              )}
            </Tabs.Panel>

            <Tabs.Panel value="demo">
              {filterBySearch(demoPipelines).length === 0 ? (
                <Card withBorder radius="md" p="xl" ta="center">
                  <Text c="dimmed" size="lg">No matching demo pipelines.</Text>
                </Card>
              ) : (
                <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
                  {filterBySearch(demoPipelines).map((p) => (
                    <PipelineCard
                      key={p.pid}
                      pipeline={p}
                      onGo={() => navigate(goRoute(p))}
                      onRename={() => openRename(p)}
                      onDelete={() => handleDelete(p.pid)}
                      deleting={deletingId === p.pid}
                      readOnly
                    />
                  ))}
                </SimpleGrid>
              )}
            </Tabs.Panel>
          </Tabs>
        )}

        {/* Create Modal */}
        <Modal
          opened={createOpen}
          onClose={() => setCreateOpen(false)}
          title={<Title order={4}>New Pipeline</Title>}
          centered
          size="md"
        >
          <Stack gap="sm">
            <TextInput
              label="Pipeline Name"
              placeholder="e.g. my-detector"
              value={createName}
              onChange={(e) => setCreateName(e.currentTarget.value)}
              required
            />
            {!local && <>
            <TextInput
              label="SLURM Account"
              placeholder={COMMUNITY_SLURM_ACCOUNT}
              value={createSlurm}
              onChange={(e) => setCreateSlurm(e.currentTarget.value)}
              description="The allocation that compute jobs for this pipeline are charged to."
            />

            {createSlurm.trim() === COMMUNITY_SLURM_ACCOUNT || !createSlurm.trim() ? (
              <Alert
                icon={<IconUsers size={16} />}
                color="orange"
                variant="light"
                title="You are using the community allocation"
              >
                <Text size="sm" mb={6}>
                  <strong>{COMMUNITY_SLURM_ACCOUNT}</strong> is a shared community account. It gives
                  you access to <strong>Expanse (SDSC)</strong> and is the quickest way to get
                  started.
                </Text>
                <Text size="sm" mb={6}>
                  Because it is shared, <strong>data you upload under it can be seen by other
                  people using this service</strong>. Do not put anything confidential there.
                </Text>
                <Text size="sm">
                  For a private allocation of your own, request one from {ALLOCATION_CONTACT_NAME}{" "}
                  at{" "}
                  <Anchor
                    href={`mailto:${ALLOCATION_CONTACT_EMAIL}?subject=${encodeURIComponent(
                      "Smart Labeler — allocation request"
                    )}`}
                  >
                    {ALLOCATION_CONTACT_EMAIL}
                  </Anchor>
                  , then enter its account code above.
                </Text>
              </Alert>
            ) : (
              <Alert icon={<IconCheck size={16} />} color="green" variant="light">
                <Text size="sm">
                  Jobs will be charged to <strong>{createSlurm.trim()}</strong>. Make sure you have
                  access to this allocation, or the jobs you submit will be rejected.
                </Text>
              </Alert>
            )}
            <TextInput
              label="Reservation Code"
              placeholder="Optional"
              value={createReservation}
              onChange={(e) => setCreateReservation(e.currentTarget.value)}
              description="If set, every compute job for this pipeline is submitted with --reservation."
            />
            </>}
            {isSegmentationFamily ? (
              // Asked as a medium rather than a "pipeline type": the choice the
              // user is making is images or video, and it cannot be changed
              // afterwards because it decides which workspace the pipeline opens.
              <Select
                label="What will you annotate?"
                description="This fixes the workspace for the pipeline and cannot be changed later."
                data={[
                  { value: TYPE.SEGMENTATION, label: "Images — segment individual images" },
                  { value: TYPE.VIDEO_SEGMENTATION, label: "Video — segment and track through a video" },
                ]}
                value={createType}
                onChange={(v) => setCreateType((v as TYPE) ?? TYPE.SEGMENTATION)}
                allowDeselect={false}
                required
              />
            ) : !activeType ? (
              <Select
                label="Pipeline Type"
                data={[
                  { value: TYPE.DETECTION, label: "Detection" },
                  { value: TYPE.SEGMENTATION, label: "Segmentation" },
                  { value: TYPE.VIDEO_SEGMENTATION, label: "Video Segmentation & Tracking" },
                ]}
                value={isDetectionType(createType) ? TYPE.DETECTION : createType}
                onChange={(v) => setCreateType((v as TYPE) ?? TYPE.DETECTION)}
                required
              />
            ) : null}
            {!local && !isSegmentationFamily && isDetectionType(createType) && (
              // Two detection workflows open into different workspaces, so the
              // choice is made here and fixed for the pipeline's lifetime.
              <Radio.Group
                label="Detection approach"
                description="This decides the pipeline's workflow and cannot be changed later."
                value={createType}
                onChange={(v) => setCreateType(v as TYPE)}
              >
                <Stack gap="xs" mt="xs">
                  <Radio
                    value={TYPE.DETECTION}
                    label="Class supports"
                    description="Annotate examples, build class supports, then detect and classify by similarity."
                  />
                  <Radio
                    value={TYPE.PROTORCD}
                    label="ProtoRCD (human-in-the-loop)"
                    description="Generate SAM3 proposals and DINOv3/BioCLIP embeddings on HPC, then label batches the triage service picks until it can decide the rest."
                  />
                </Stack>
              </Radio.Group>
            )}
            <Textarea
              label="Description"
              placeholder={`What will this pipeline ${
                createType === TYPE.VIDEO_SEGMENTATION ? "track"
                  : createType === TYPE.SEGMENTATION ? "segment"
                    : "detect"
              }?`}
              value={createDesc}
              onChange={(e) => setCreateDesc(e.currentTarget.value)}
              autosize
              minRows={2}
            />
            <Button
              mt="xs"
              onClick={handleCreate}
              loading={creating}
              disabled={!createName.trim()}
              leftSection={<IconPlus size={16} />}
            >
              Create & Open
            </Button>
          </Stack>
        </Modal>

        {/* Rename Modal */}
        <Modal
          opened={!!renameId}
          onClose={() => setRenameId(null)}
          title={<Title order={4}>Edit Pipeline</Title>}
          centered
          size="md"
        >
          <Stack gap="sm">
            <TextInput
              label="Name"
              value={renameName}
              onChange={(e) => setRenameName(e.currentTarget.value)}
              required
            />
            {!local && (
              <TextInput
                label="SLURM Account"
                placeholder="e.g. PAS1234"
                value={renameSlurm}
                onChange={(e) => setRenameSlurm(e.currentTarget.value)}
              />
            )}
            {!local && (
              <TextInput
                label="Reservation Code"
                placeholder="Optional"
                value={renameReservation}
                onChange={(e) => setRenameReservation(e.currentTarget.value)}
                description="Leave empty to submit jobs without a reservation."
              />
            )}
            <Textarea
              label="Description"
              value={renameDesc}
              onChange={(e) => setRenameDesc(e.currentTarget.value)}
              autosize
              minRows={2}
            />
            <Button
              onClick={() => handleRename(renameId || "")}
              loading={renaming}
              disabled={!renameName.trim()}
            >
              Save
            </Button>
          </Stack>
        </Modal>

        {/* Upload Data Modal */}
        <Modal
          opened={uploadOpen}
          onClose={() => setUploadOpen(false)}
          title={<Title order={4}>Upload Data to Tapis</Title>}
          centered
          size="lg"
        >
          <Formik
            innerRef={uploadFormRef}
            initialValues={{ destPath: "" }}
            onSubmit={() => {}}
          >
            {({ values }) => (
              <Stack gap="md">
                <Select
                  label="Target System"
                  data={allowed_systems}
                  value={uploadSystem}
                  onChange={(v) => setUploadSystem(v ?? "")}
                  required
                />
                <FormikTapisFileWrapper
                  name="destPath"
                  label="Destination Path"
                  description="Directory on the target system where files will be uploaded"
                  systemId={uploadSystem}
                  dirs={true}
                  files={false}
                  disabled={!uploadSystem}
                  required
                />

                {/* Drop zone */}
                <Box
                  onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragOver(false);
                    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
                  }}
                  style={{
                    border: `2px dashed ${dragOver ? "#228be6" : "#ced4da"}`,
                    borderRadius: 8,
                    padding: "20px 16px",
                    textAlign: "center",
                    background: dragOver ? "#e7f5ff" : "#f8f9fa",
                    transition: "all 0.15s ease",
                  }}
                >
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    style={{ display: "none" }}
                    onChange={(e) => { if (e.target.files) addFiles(e.target.files); }}
                  />
                  <input
                    ref={dirInputRef}
                    type="file"
                    multiple
                    style={{ display: "none" }}
                    {...{ webkitdirectory: "" } as any}
                    onChange={(e) => { if (e.target.files) addFiles(e.target.files, true); }}
                  />
                  <IconUpload size={28} color="#868e96" style={{ marginBottom: 6 }} />
                  <Text size="sm" c="dimmed" mb="xs">Drag & drop files here, or</Text>
                  <Group justify="center" gap="xs">
                    <Button size="xs" variant="light" onClick={() => fileInputRef.current?.click()}>
                      Select Files
                    </Button>
                    <Button size="xs" variant="light" onClick={() => dirInputRef.current?.click()}>
                      Select Directory
                    </Button>
                  </Group>
                </Box>

                {uploadResult === "success" && (
                  <Alert icon={<IconCheck size={16} />} color="green" variant="light">
                    All {uploadItems.length} file{uploadItems.length > 1 ? "s" : ""} uploaded successfully.
                  </Alert>
                )}
                {uploadResult === "partial" && (
                  <Alert icon={<IconAlertCircle size={16} />} color="orange" variant="light">
                    Some files failed to upload. Check the list below for details.
                  </Alert>
                )}
                {uploadResult === "error" && (
                  <Alert icon={<IconAlertCircle size={16} />} color="red" variant="light">
                    Upload failed. Please check your connection and destination path, then try again.
                  </Alert>
                )}

                <Button
                  leftSection={<IconUpload size={16} />}
                  onClick={handleUpload}
                  loading={isUploading}
                  disabled={!uploadItems.some(i => uploadStates[i.relativePath]?.status !== "done") || !uploadSystem || !values.destPath.trim() || isUploading}
                >
                  {uploadResult === "error" || uploadResult === "partial" ? "Retry Failed" : `Upload${uploadItems.length > 0 ? ` ${uploadItems.filter(i => uploadStates[i.relativePath]?.status !== "done").length} file${uploadItems.filter(i => uploadStates[i.relativePath]?.status !== "done").length !== 1 ? "s" : ""}` : ""}`}
                </Button>

                {/* File list with progress */}
                {uploadItems.length > 0 && (
                  <Stack gap="xs">
                    {uploadItems.map(({ file, relativePath }) => {
                      const state = uploadStates[relativePath];
                      const status = state?.status ?? "idle";
                      return (
                        <Box
                          key={relativePath}
                          style={{
                            border: "1px solid #dee2e6",
                            borderRadius: 6,
                            padding: "8px 10px",
                          }}
                        >
                          <Group justify="space-between" mb={status === "uploading" ? 4 : 0}>
                            <Group gap="xs" style={{ flex: 1, minWidth: 0 }}>
                              <IconFile size={14} color="#868e96" />
                              <Text size="sm" truncate style={{ flex: 1 }}>{relativePath}</Text>
                              <Text size="xs" c="dimmed" style={{ whiteSpace: "nowrap" }}>
                                {(file.size / 1024).toFixed(1)} KB
                              </Text>
                            </Group>
                            <Group gap={4}>
                              {status === "done" && <IconCheck size={14} color="green" />}
                              {status === "error" && <Text size="xs" c="red">failed</Text>}
                              {status !== "uploading" && (
                                <ActionIcon
                                  size="xs"
                                  variant="subtle"
                                  color="gray"
                                  onClick={() => removeUploadFile(relativePath)}
                                >
                                  <IconX size={12} />
                                </ActionIcon>
                              )}
                            </Group>
                          </Group>
                          {status === "uploading" && (
                            <Progress value={state.progress} size="xs" animated />
                          )}
                        </Box>
                      );
                    })}
                  </Stack>
                )}
              </Stack>
            )}
          </Formik>
        </Modal>
      </Container>
    </IndexAppShell>
  );
}

function PipelineCard({
  pipeline,
  onGo,
  onRename,
  onDelete,
  deleting,
  readOnly = false,
}: {
  pipeline: Pipeline;
  onGo: () => void;
  onRename: (pipelineId: string) => void;
  onDelete: (pipelineId: string) => void;
  deleting: boolean;
  readOnly?: boolean;
}) {
  return (
    <Card withBorder radius="md" padding="lg" style={{ display: "flex", flexDirection: "column" }}>
      <Group justify="space-between" align="flex-start" mb="xs">
        <Text fw={600} size="md" style={{ flex: 1 }}>
          {pipeline.name ?? `Pipeline ${pipeline.pid}`}
        </Text>
        {!readOnly && (
          <Group gap={4}>
            <Tooltip label="Rename">
              <ActionIcon variant="subtle" size="sm" onClick={() => onRename(pipeline.pid)}>
                <IconEdit size={14} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Delete">
              <ActionIcon
                variant="subtle"
                size="sm"
                color="red"
                loading={deleting}
                onClick={() => onDelete(pipeline.pid)}
              >
                <IconTrash size={14} />
              </ActionIcon>
            </Tooltip>
          </Group>
        )}
      </Group>

      <Text size="xs" c="dimmed" ff="monospace" mb="xs">
        ID: {pipeline.pid}
      </Text>

      {pipeline.description && (
        <Text size="sm" c="dimmed" mb="xs" lineClamp={2}>
          {pipeline.description}
        </Text>
      )}

      <Group gap="xs" mb="md" mt="auto">
        {pipeline.slurm_account && (
          <Badge variant="light" size="sm">
            {pipeline.slurm_account}
          </Badge>
        )}
        {pipeline.type === TYPE.PROTORCD && (
          <Badge variant="light" color="grape" size="sm">
            ProtoRCD
          </Badge>
        )}
        {pipeline.is_demo && (
          <Badge variant="outline" color="gray" size="sm">
            demo
          </Badge>
        )}
      </Group>

      <Button
        fullWidth
        leftSection={<IconRocket size={16} />}
        onClick={onGo}
        variant="light"
      >
        Open Pipeline
      </Button>
    </Card>
  );
}

export function clientLoader() {
  return [];
}
clientLoader.hydrate = true;
