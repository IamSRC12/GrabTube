import { motion } from "framer-motion";
import { Download, FolderOpen, ListVideo, Play, Save, Search, Sparkles, X } from "lucide-react";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useJobsSocket } from "./hooks/useJobsSocket";
import { useToast } from "./components/Toast";
import { api } from "./lib/api";
import { getDesktopApi } from "./lib/desktop";
import { AUDIO_QUALITIES, VIDEO_QUALITIES, type ProbeItem } from "./lib/schemas";
import { parseTime } from "./lib/time";
import { Button, Card, ConnectionPill, EmptyState, QueueRow, SkeletonCards, TopBar } from "./components/ui";
import { PathDialog } from "./components/PathDialog";
import { canonicalUrl, extractUrls, formatBytes, formatDuration, truncateMiddle } from "./lib/format";

type Sel = { kind: "video" | "audio"; quality: string };
type Action = "pause" | "resume" | "cancel" | "retry";
const HEIGHT: Record<string, number> = { "2160p": 2160, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360 };
const TERMINAL = ["done", "error", "cancelled"];
const keyOf = (it: ProbeItem) => it.video_id || it.url;

function qualityFor(sel: Sel) {
  if (sel.kind === "audio") {
    const m = sel.quality.match(/MP3 (\d+)/);
    return m ? { quality: sel.quality, audio_bitrate: m[1] } : { quality: "M4A", audio_bitrate: "passthrough" };
  }
  return { quality: sel.quality, audio_bitrate: "192" };
}

function mergeLinks(current: string, add: string[]) {
  const out = extractUrls(current);
  const seen = new Set(out.map(canonicalUrl));
  let added = 0;
  for (const u of add) {
    const k = canonicalUrl(u);
    if (!seen.has(k)) { seen.add(k); out.push(u); added++; }
  }
  return { text: out.join("\n"), added };
}

export default function App() {
  const toast = useToast();
  const { jobs, state: wsState, transport, upsertJob, removeJob } = useJobsSocket({ flushIntervalMs: 120 });

  const [theme, setTheme] = useState(() => localStorage.getItem("grabtube-theme") || "dark");
  const [urlText, setUrlText] = useState("");
  const [aiText, setAiText] = useState("");
  const [extracting, setExtracting] = useState(false);
  const [probing, setProbing] = useState(false);
  const [queueing, setQueueing] = useState(false);
  const [probeItems, setProbeItems] = useState<ProbeItem[]>([]);
  const [probeErrors, setProbeErrors] = useState<{ url: string; message: string }[]>([]);
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [sel, setSel] = useState<Sel>({ kind: "video", quality: "1080p" });
  const [videoOnly, setVideoOnly] = useState(false);
  const [clipStart, setClipStart] = useState("");
  const [clipEnd, setClipEnd] = useState("");
  const [preview, setPreview] = useState<ProbeItem | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [concurrency, setConcurrency] = useState(3);
  const [maxUrls, setMaxUrls] = useState(25);
  const [cookiesPresent, setCookiesPresent] = useState(false);
  const [cookieText, setCookieText] = useState("");
  const [downloadDir, setDownloadDir] = useState<string | null>(null);
  const [desktop, setDesktop] = useState(false);
  const [showPathDialog, setShowPathDialog] = useState(false);
  const [autoSaving, setAutoSaving] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  const linksRef = useRef<HTMLTextAreaElement>(null);
  const urlRef = useRef(urlText);
  urlRef.current = urlText;
  const fetchRef = useRef<() => void>(() => {});

  const jobsArray = useMemo(() => Object.values(jobs), [jobs]);
  const doneJobs = jobsArray.filter((j) => j.status === "done");
  const unsaved = doneJobs.filter((j) => !j.savedPath);
  const linkCount = useMemo(() => extractUrls(urlText).length, [urlText]);
  const selectedItems = probeItems.filter((it) => checked[keyOf(it)]);
  const maxHeight = useMemo(() => Math.max(0, ...probeItems.flatMap((i) => i.heights)), [probeItems]);

  // ---------- setup ----------
  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("light", theme === "light");
    root.classList.toggle("dark", theme !== "light");
    root.dataset.theme = theme;
    localStorage.setItem("grabtube-theme", theme);
  }, [theme]);

  useEffect(() => {
    api.settings().then((s) => { setConcurrency(s.concurrency); setMaxUrls(s.max_urls); }).catch(() => {});
    api.cookies().then((c) => setCookiesPresent(c.present)).catch(() => {});
    api.getDownloadDir().then((d) => setDownloadDir(d.path)).catch(() => {});
    getDesktopApi().then((d) => setDesktop(!!d));
  }, []);

  // ---------- links ----------
  const addLinks = useCallback((urls: string[]) => {
    const r = mergeLinks(urlRef.current, urls);
    urlRef.current = r.text;
    setUrlText(r.text);
    return r.added;
  }, []);

  const runAiExtract = useCallback(async (text: string) => {
    if (!text.trim()) return;
    setExtracting(true);
    try {
      const res = await api.extractUrls(text);
      if (!res.urls.length) { toast.warning("No supported links found in that text."); return; }
      const added = addLinks(res.urls);
      setAiText("");
      linksRef.current?.focus();
      linksRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      const limited = res.total > res.urls.length ? ` Only the first ${res.urls.length} of ${res.total} were kept.` : "";
      toast.success(`Found ${res.count} link${res.count === 1 ? "" : "s"}. Added ${added} new to your list.${limited}`, {
        title: res.source === "ai" ? "AI extract" : "Link extract",
        action: { label: "Fetch info now", onClick: () => fetchRef.current() },
      });
    } catch (e) {
      toast.error("Link extraction failed.", { details: [String(e)] });
    } finally {
      setExtracting(false);
    }
  }, [addLinks, toast]);

  const onLinksPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const text = e.clipboardData.getData("text");
    const urls = extractUrls(text);
    if (urls.length) { e.preventDefault(); addLinks(urls); }        // cleans messy pastes
    else if (/youtu|facebook|instagram|twitter|\bx\.com/i.test(text)) { e.preventDefault(); void runAiExtract(text); }
  };

  // ---------- probe / queue ----------
  const probe = useCallback(async (): Promise<ProbeItem[] | null> => {
    const urls = extractUrls(urlRef.current);
    if (!urls.length) { toast.warning("Paste at least one video link first."); linksRef.current?.focus(); return null; }
    if (urls.length > maxUrls) toast.info(`Only the first ${maxUrls} links are used per batch.`);
    setProbing(true);
    setProbeItems([]);
    setProbeErrors([]);
    try {
      const res = await api.probe(urls.slice(0, maxUrls));
      setProbeItems(res.items);
      setProbeErrors(res.errors);
      setChecked(Object.fromEntries(res.items.map((it) => [keyOf(it), true])));
      if (!res.items.length) toast.warning("No videos found.", { details: res.errors.map((x) => `${x.url}: ${x.message}`) });
      return res.items;
    } catch (e) {
      toast.error("Could not fetch video info.", { details: [String(e)] });
      return null;
    } finally {
      setProbing(false);
    }
  }, [maxUrls, toast]);
  fetchRef.current = () => { void probe(); };

  const clipRange = (): { cs: number | null; ce: number | null } | null => {
    if (!clipStart.trim() && !clipEnd.trim()) return { cs: null, ce: null };
    const cs = clipStart.trim() ? parseTime(clipStart) : 0;
    const ce = clipEnd.trim() ? parseTime(clipEnd) : null;
    if (cs === null || (clipEnd.trim() && ce === null)) { toast.warning("Clip times look wrong. Use m:ss, e.g. 1:30."); return null; }
    if (ce !== null && ce <= cs) { toast.warning("Clip end must be after the start."); return null; }
    return { cs, ce };
  };

  const queueItems = async (items: ProbeItem[]) => {
    if (!items.length) { toast.warning("Tick at least one video first."); return; }
    const clip = clipRange();
    if (!clip) return;
    const q = qualityFor(sel);
    setQueueing(true);
    try {
      const created = await api.createJobs(items.map((it) => ({
        video_id: it.video_id, url: it.url, title: it.title, uploader: it.uploader, duration: it.duration,
        thumbnail: it.thumbnail, kind: sel.kind, quality: q.quality, audio_bitrate: q.audio_bitrate,
        video_only: sel.kind === "video" && videoOnly,
        clip_start: clip.cs, clip_end: clip.ce,
      })));
      created.forEach((j) => upsertJob({ id: j.id, url: j.url, title: j.title, thumbnail: j.thumbnail, quality: j.quality, status: "queued", percent: 0 }));
      toast.success(`Queued ${created.length} download${created.length === 1 ? "" : "s"}.`,
        downloadDir ? { details: [`Saving to ${downloadDir}`] } : undefined);
      setProbeItems([]);
      setProbeErrors([]);
      setUrlText("");
      urlRef.current = "";
      document.getElementById("queue")?.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) {
      toast.error("Could not queue downloads.", { details: [String(e)] });
    } finally {
      setQueueing(false);
    }
  };

  const downloadNow = async () => {
    const items = await probe();
    if (items?.length) await queueItems(items);
  };

  // ---------- folder ----------
  const saveDir = useCallback(async (path: string) => {
    try {
      const r = await api.setDownloadDir(path);
      setDownloadDir(r.path);
      if (r.path) toast.success("Download folder set", { details: [r.path] });
      else toast.info("Download folder cleared.");
      return true;
    } catch (e) {
      toast.error("That folder can't be used.", { details: [e instanceof Error ? e.message : String(e)] });
      return false;
    }
  }, [toast]);

  const pickDownloadDir = useCallback(async () => {
    const d = await getDesktopApi(1500);
    if (!d?.pick_folder) { setShowPathDialog(true); return; }
    try {
      const chosen = await d.pick_folder(downloadDir);
      if (chosen) await saveDir(chosen);
    } catch (e) {
      toast.error("Folder dialog failed.", { details: [String(e)], action: { label: "Type a path instead", onClick: () => setShowPathDialog(true) } });
    }
  }, [downloadDir, saveDir, toast]);

  const openFolderAction = (dir: string) =>
    desktop ? { action: { label: "Open folder", onClick: () => void getDesktopApi().then((d) => d?.open_path?.(dir)) } } : undefined;

  const handleAutoSave = async () => {
    if (!downloadDir) {
      toast.warning("Choose a download folder first.", { action: { label: "Choose folder", onClick: () => void pickDownloadDir() } });
      return;
    }
    if (!unsaved.length) { toast.info("Every finished file is already in your folder."); return; }
    setAutoSaving(true);
    try {
      const r = await api.autoSave(unsaved.map((j) => j.id));
      const fails = r.results.filter((x) => !x.saved).map((x) => `${jobs[x.job_id]?.title || x.job_id}: ${x.error || "unknown error"}`);
      if (r.saved_count && !fails.length) toast.success(`Saved ${r.saved_count} file(s) to ${r.directory}`, openFolderAction(r.directory));
      else if (r.saved_count) toast.warning(`Saved ${r.saved_count}, ${fails.length} failed.`, { details: fails });
      else toast.error(r.message || "No files were saved.", { details: fails });
    } catch (e) {
      toast.error("Save request failed. Is the backend running?", { details: [String(e)] });
    } finally {
      setAutoSaving(false);
    }
  };

  // ---------- queue actions ----------
  const jobAction = useCallback(async (id: string, action: Action) => {
    try { await api.jobAction(id, action); }
    catch (e) { toast.error(`Could not ${action} the download.`, { details: [String(e)] }); }
  }, [toast]);
  const onPause = useCallback((id: string) => void jobAction(id, "pause"), [jobAction]);
  const onResume = useCallback((id: string) => void jobAction(id, "resume"), [jobAction]);
  const onCancel = useCallback((id: string) => void jobAction(id, "cancel"), [jobAction]);
  const onRetry = useCallback((id: string) => void jobAction(id, "retry"), [jobAction]);
  const onRemove = useCallback(async (id: string) => {
    try { await api.removeJob(id); removeJob(id); } catch (e) { toast.error("Remove failed.", { details: [String(e)] }); }
  }, [removeJob, toast]);
  const onReveal = useCallback((path: string) => void getDesktopApi().then((d) => d?.reveal_in_explorer?.(path)), []);
  const onDownload = useCallback((id: string) => {
    api.downloadFile(id).catch((e) => toast.error("Download link failed.", { details: [String(e)] }));
  }, [toast]);
  const onCopyUrl = useCallback((url: string) => {
    navigator.clipboard?.writeText(url).then(() => toast.success("URL copied"), () => toast.warning("Clipboard unavailable"));
  }, [toast]);

  const control = async (a: "start_all" | "pause_all" | "cancel_all" | "clear_completed") => {
    try {
      await api.control(a);
      if (a === "clear_completed") jobsArray.filter((j) => TERMINAL.includes(j.status)).forEach((j) => removeJob(j.id));
    } catch (e) { toast.error("Action failed.", { details: [String(e)] }); }
  };

  // ---------- keyboard + drag & drop ----------
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "l") { e.preventDefault(); linksRef.current?.focus(); }
      if (e.key === "Escape") setPreview(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    let depth = 0;
    const enter = (e: DragEvent) => { e.preventDefault(); depth++; setDragActive(true); };
    const over = (e: DragEvent) => e.preventDefault();
    const leave = () => { depth = Math.max(0, depth - 1); if (!depth) setDragActive(false); };
    const drop = async (e: DragEvent) => {
      e.preventDefault();
      depth = 0;
      setDragActive(false);
      let text = e.dataTransfer?.getData("text/uri-list") || e.dataTransfer?.getData("text/plain") || "";
      const file = e.dataTransfer?.files?.[0];
      if (!text.trim() && file && /\.(txt|csv|md|html?)$/i.test(file.name)) text = await file.text();
      if (!text.trim()) return;
      const urls = extractUrls(text);
      if (urls.length) toast.success(`Added ${addLinks(urls)} link(s).`);
      else void runAiExtract(text);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [addLinks, runAiExtract, toast]);

  const groups = useMemo(() => {
    const m = new Map<string, { key: string; title: string; items: ProbeItem[] }>();
    for (const it of probeItems) {
      const k = it.playlist_title || "";
      if (!m.has(k)) m.set(k, { key: k || "_single", title: k, items: [] });
      m.get(k)!.items.push(it);
    }
    return Array.from(m.values());
  }, [probeItems]);

  const qualities: string[] = sel.kind === "video" ? [...VIDEO_QUALITIES] : [...AUDIO_QUALITIES];

  // ---------- render ----------
  return (
    <div className="min-h-screen pb-20">
      <TopBar theme={theme} onTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))} onSettings={() => setSettingsOpen((v) => !v)} />

      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center gap-2 px-4">
        <ConnectionPill state={wsState} transport={transport ?? undefined} />
        <button className="btn-ghost !px-2.5 !py-1 text-xs" onClick={() => void pickDownloadDir()} title={downloadDir || "Choose where files are saved"}>
          <FolderOpen size={13} />
          {downloadDir ? truncateMiddle(downloadDir, 56) : <span className="text-ember">Choose download folder</span>}
        </button>
      </div>

      {settingsOpen && (
        <div className="mx-auto mt-3 w-full max-w-6xl px-4" role="dialog" aria-label="Settings">
          <div className="card space-y-4 p-4">
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2 text-sm">
                Parallel downloads
                <select className="field !w-20 !py-2" value={concurrency}
                        onChange={(e) => { const v = Number(e.target.value); setConcurrency(v); api.setConcurrency(v).catch(() => toast.error("Could not save setting.")); }}>
                  {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
              <span className="text-xs opacity-60">Max {maxUrls} links per batch · temp files auto-purge after 2h</span>
              <button className="btn-ghost ml-auto" onClick={() => setSettingsOpen(false)}><X size={14} /> Close</button>
            </div>

            <div className="border-t border-white/10 pt-3">
              <p className="text-sm font-semibold">Download folder</p>
              <p className="mt-1 text-xs opacity-60">Finished files are moved here automatically as "Video title.mp4".</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="flex-1 truncate text-xs opacity-80" title={downloadDir || ""}>{downloadDir || "No folder selected"}</span>
                <button className="btn-ghost text-xs" onClick={() => void pickDownloadDir()}><FolderOpen size={12} /> Choose</button>
                <button className="btn-ghost text-xs" onClick={() => setShowPathDialog(true)}>Type path</button>
                {downloadDir && <button className="btn-ghost text-xs text-ember" onClick={() => void saveDir("")}>Clear</button>}
              </div>
            </div>

            <div className="border-t border-white/10 pt-3">
              <p className="text-sm font-semibold">Site cookies <span className="font-normal opacity-60">(YouTube, Facebook, Instagram, X · private, members-only & age-gated)</span></p>
              {cookiesPresent ? (
                <div className="mt-2 flex items-center gap-2 text-sm">
                  <span className="text-green-400">● Cookies saved</span>
                  <button className="btn-ghost" onClick={() => api.deleteCookies().then(() => { setCookiesPresent(false); toast.success("Cookies removed."); })}>Remove</button>
                </div>
              ) : (
                <div className="mt-2 space-y-2">
                  <textarea value={cookieText} onChange={(e) => setCookieText(e.target.value)} rows={3} className="field font-mono" placeholder="# Netscape HTTP Cookie File ..." />
                  <button className="btn-ghost" onClick={() => api.saveCookies(cookieText).then(() => { setCookieText(""); setCookiesPresent(true); toast.success("Cookies saved."); }, (e) => toast.error(String(e)))}>Save cookies</button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      <main className="mx-auto mt-4 w-full max-w-6xl space-y-5 px-4">
        <section className="card space-y-4 p-4">
          <div>
            <label htmlFor="links" className="mb-1.5 flex items-center justify-between text-sm font-semibold">
              <span>Links <span className="font-normal opacity-60">(YouTube · Facebook · Instagram · Twitter/X — one per line · Ctrl+L to focus · Ctrl+Enter to fetch · drag &amp; drop works)</span></span>
              {linkCount > 0 && <span className="font-mono text-xs text-gold">{linkCount} link{linkCount === 1 ? "" : "s"}</span>}
            </label>
            <textarea id="links" ref={linksRef} rows={4} value={urlText} className="field font-mono" spellCheck={false}
                      placeholder="https://www.youtube.com/watch?v=…&#10;https://www.facebook.com/watch?v=…&#10;https://www.instagram.com/reel/…&#10;https://x.com/user/status/…"
                      onChange={(e) => setUrlText(e.target.value)} onPaste={onLinksPaste}
                      onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); void probe(); } }} />
          </div>

          <div>
            <label htmlFor="ai" className="mb-1.5 block text-sm font-semibold">
              AI extract <span className="font-normal opacity-60">(paste an email, chat or doc and the links are pulled into the box above automatically)</span>
            </label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <textarea id="ai" rows={2} value={aiText} className="field flex-1" placeholder="Paste messy text here…"
                        onChange={(e) => setAiText(e.target.value)}
                        onPaste={(e) => { const t = e.clipboardData.getData("text"); if (t.trim()) { e.preventDefault(); setAiText(t); void runAiExtract(t); } }} />
              <Button variant="secondary" loading={extracting} disabled={!aiText.trim()} onClick={() => void runAiExtract(aiText)} leftIcon={<Sparkles size={15} />}>
                {extracting ? "Extracting…" : "Extract links"}
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-white/10 pt-4">
            <div className="flex rounded-xl border border-white/10 p-1" role="group" aria-label="Format">
              {(["video", "audio"] as const).map((k) => (
                <button key={k} onClick={() => setSel({ kind: k, quality: k === "video" ? "1080p" : "MP3 192" })}
                        className={`rounded-lg px-4 py-1.5 text-sm font-semibold transition ${sel.kind === k ? "bg-ember text-white" : "opacity-60 hover:opacity-100"}`}>
                  {k === "video" ? "Video (MP4)" : "Audio"}
                </button>
              ))}
            </div>
            {sel.kind === "video" && (
              <label className="flex cursor-pointer items-center gap-1.5 rounded-xl border border-white/10 px-3 py-2 text-sm"
                     title="Download the video stream only — the file will be silent (no audio track)">
                <input type="checkbox" checked={videoOnly} onChange={(e) => setVideoOnly(e.target.checked)}
                       className="accent-[#FF4D3D]" />
                No audio (mute)
              </label>
            )}
            <select className="field !w-auto !py-2" value={sel.quality} aria-label="Quality" onChange={(e) => setSel((s) => ({ ...s, quality: e.target.value }))}>
              {qualities.map((q) => (
                <option key={q} value={q}>{maxHeight && HEIGHT[q] > maxHeight ? `${q} (not offered, uses best lower)` : q}</option>
              ))}
            </select>
            <div className="flex items-center gap-1.5 text-sm">
              <span className="opacity-60">Clip</span>
              <input className="field !w-20 !py-2 font-mono" value={clipStart} onChange={(e) => setClipStart(e.target.value)} placeholder="0:00" aria-label="Clip start" />
              <span className="opacity-50">to</span>
              <input className="field !w-20 !py-2 font-mono" value={clipEnd} onChange={(e) => setClipEnd(e.target.value)} placeholder="end" aria-label="Clip end" />
            </div>
            <div className="ml-auto flex gap-2">
              <Button variant="secondary" loading={probing} disabled={!linkCount} onClick={() => void probe()} leftIcon={<Search size={15} />}>Fetch & review</Button>
              <Button variant="primary" loading={queueing} disabled={!linkCount || probing} onClick={() => void downloadNow()} leftIcon={<Download size={15} />}>Download now</Button>
            </div>
          </div>
        </section>

        {probeErrors.length > 0 && (
          <div className="card border-red-500/30 p-3 text-sm">
            <p className="font-semibold text-red-400">{probeErrors.length} link(s) failed</p>
            <ul className="mt-1 space-y-0.5 text-xs opacity-80">
              {probeErrors.map((e) => <li key={e.url} data-selectable>{truncateMiddle(e.url, 70)}: {e.message}</li>)}
            </ul>
          </div>
        )}

        {probing && <SkeletonCards n={3} />}

        {probeItems.length > 0 && (
          <section className="space-y-4">
            <div className="card flex flex-wrap items-center gap-2 p-3">
              <span className="text-sm font-semibold">{selectedItems.length} of {probeItems.length} selected</span>
              <button className="btn-ghost text-xs" onClick={() => setChecked(Object.fromEntries(probeItems.map((i) => [keyOf(i), true])))}>Select all</button>
              <button className="btn-ghost text-xs" onClick={() => setChecked({})}>None</button>
              <Button className="ml-auto" variant="primary" loading={queueing} disabled={!selectedItems.length} onClick={() => void queueItems(selectedItems)} leftIcon={<Download size={15} />}>
                Download selected ({selectedItems.length}) · {sel.quality}
              </Button>
            </div>
            {groups.map((g) => (
              <div key={g.key}>
                {g.title && (
                  <div className="mb-2 flex items-center gap-2 text-sm">
                    <ListVideo size={16} className="text-gold" />
                    <span className="font-bold">{g.title}</span>
                    <span className="text-xs opacity-60">{g.items.length} videos</span>
                    <button className="btn-ghost ml-auto text-xs" onClick={() => void queueItems(g.items)}><Download size={12} /> Whole playlist</button>
                  </div>
                )}
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {g.items.map((it) => (
                    <ProbeCard key={keyOf(it)} item={it} size={it.estimated_sizes?.[sel.quality] ?? null}
                               checked={!!checked[keyOf(it)]}
                               onCheck={(v) => setChecked((p) => ({ ...p, [keyOf(it)]: v }))}
                               onPreview={() => (it.video_id ? setPreview(it) : window.open(it.url, "_blank", "noopener"))} />
                  ))}
                </div>
              </div>
            ))}
          </section>
        )}

        <section id="queue">
          <Card padded={false}
                title={`Queue${jobsArray.length ? ` · ${doneJobs.length}/${jobsArray.length} done` : ""}`}
                actions={jobsArray.length ? (
                  <>
                    {downloadDir && unsaved.length > 0 && (
                      <Button size="sm" variant="primary" loading={autoSaving} onClick={() => void handleAutoSave()} leftIcon={<Save size={13} />}>
                        Save to folder ({unsaved.length})
                      </Button>
                    )}
                    {!desktop && doneJobs.length >= 2 && (
                      <Button size="sm" variant="ghost" onClick={() => api.downloadZip(doneJobs.map((j) => j.id)).catch((e) => toast.error(String(e)))}>ZIP all</Button>
                    )}
                    <Button size="sm" variant="ghost" onClick={() => void control("start_all")}>Start all</Button>
                    <Button size="sm" variant="ghost" onClick={() => void control("pause_all")}>Pause all</Button>
                    <Button size="sm" variant="ghost" onClick={() => void control("cancel_all")}>Cancel all</Button>
                    <Button size="sm" variant="ghost" onClick={() => void control("clear_completed")}>Clear finished</Button>
                  </>
                ) : undefined}>
            {jobsArray.length === 0 ? (
              <EmptyState title="Nothing queued yet" description="Paste links above, then click Download now." />
            ) : (
              <ul className="m-0 list-none p-0">
                {jobsArray.map((j) => (
                  <QueueRow key={j.id} job={j} onPause={onPause} onResume={onResume} onCancel={onCancel} onRetry={onRetry}
                            onRemove={onRemove} onCopyUrl={onCopyUrl}
                            onReveal={desktop ? onReveal : undefined} onDownload={desktop ? undefined : onDownload} />
                ))}
              </ul>
            )}
          </Card>
        </section>
      </main>

      {preview && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/80 p-4" role="dialog" aria-modal="true" onClick={() => setPreview(null)}>
          <div className="card w-full max-w-3xl overflow-hidden !bg-coallight" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between gap-2 p-3">
              <p className="truncate text-sm font-bold">{preview.title}</p>
              <button className="btn-ghost" onClick={() => setPreview(null)} aria-label="Close preview"><X size={14} /></button>
            </div>
            <div className="aspect-video w-full bg-black">
              <iframe src={`https://www.youtube-nocookie.com/embed/${preview.video_id}?rel=0`} title={preview.title} className="h-full w-full"
                      allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowFullScreen />
            </div>
            <p className="p-3 text-xs opacity-60">Length {formatDuration(preview.duration)}. Use it to find clip times.</p>
          </div>
        </div>
      )}

      {showPathDialog && (
        <PathDialog initial={downloadDir ?? ""} onCancel={() => setShowPathDialog(false)}
                    onConfirm={async (p) => { if (await saveDir(p)) setShowPathDialog(false); }} />
      )}

      {dragActive && (
        <div className="pointer-events-none fixed inset-0 z-40 grid place-items-center border-4 border-dashed border-gold/60 bg-black/50">
          <p className="text-lg font-bold text-gold">Drop links or a .txt file</p>
        </div>
      )}
    </div>
  );
}

function ProbeCard({ item, checked, size, onCheck, onPreview }: {
  item: ProbeItem; checked: boolean; size: number | null; onCheck: (v: boolean) => void; onPreview: () => void;
}) {
  return (
    <motion.article layout initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
                    className={`card cursor-pointer overflow-hidden ${checked ? "ring-2 ring-ember/70" : "opacity-70"}`}
                    onClick={() => onCheck(!checked)}>
      <div className="relative">
        {item.thumbnail ? <img src={item.thumbnail} alt="" loading="lazy" className="aspect-video w-full object-cover" /> : <div className="skeleton aspect-video" />}
        <span className="absolute bottom-2 right-2 rounded-md bg-black/80 px-1.5 py-0.5 text-[11px] font-semibold text-gold">{formatDuration(item.duration)}</span>
        <label className="absolute left-2 top-2 flex items-center gap-1.5 rounded-md bg-black/80 px-2 py-1 text-xs text-white" onClick={(e) => e.stopPropagation()}>
          <input type="checkbox" checked={checked} onChange={(e) => onCheck(e.target.checked)} className="accent-[#FF4D3D]" /> include
        </label>
        <button onClick={(e) => { e.stopPropagation(); onPreview(); }} aria-label={`Preview ${item.title}`}
                className="absolute right-2 top-2 rounded-md bg-black/80 p-1.5 text-gold hover:text-white"><Play size={14} /></button>
      </div>
      <div className="p-3">
        <p className="line-clamp-2 text-sm font-bold leading-snug">{item.title}</p>
        <p className="mt-1 flex justify-between gap-2 text-xs opacity-60">
          <span className="truncate">{item.uploader}</span>
          <span className="shrink-0 font-mono">{size ? `~${formatBytes(size)}` : ""}</span>
        </p>
      </div>
    </motion.article>
  );
}
