import type { JobRead, ProbeItem } from "./schemas";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  if (!r.ok) {
    const body = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error((body as { detail?: string }).detail || `Request failed (${r.status})`);
  }
  return r.json() as Promise<T>;
}

export const api = {
  probe: (urls: string[]) =>
    req<{ items: ProbeItem[]; errors: { url: string; message: string }[] }>("/api/probe", {
      method: "POST",
      body: JSON.stringify({ urls }),
    }),
  createJobs: (items: object[]) => req<JobRead[]>("/api/jobs", { method: "POST", body: JSON.stringify({ items }) }),
  listJobs: () => req<JobRead[]>("/api/jobs"),
  jobAction: (id: string, action: "pause" | "resume" | "cancel" | "retry") =>
    req<JobRead>(`/api/jobs/${id}/${action}`, { method: "POST" }),
  removeJob: (id: string) =>
    req<{ ok: boolean }>(`/api/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  control: (action: "start_all" | "pause_all" | "cancel_all" | "clear_completed") =>
    req<{ ok: boolean }>("/api/jobs/control", { method: "POST", body: JSON.stringify({ action }) }),
  settings: () => req<{ concurrency: number; max_urls: number }>("/api/settings"),
  setConcurrency: (concurrency: number) =>
    req<{ concurrency: number; max_urls: number }>("/api/settings", { method: "PUT", body: JSON.stringify({ concurrency }) }),
  cookies: () => req<{ present: boolean; size: number }>("/api/cookies"),
  saveCookies: (cookies: string) =>
    req<{ present: boolean; size: number }>("/api/cookies", { method: "POST", body: JSON.stringify({ cookies }) }),
  deleteCookies: () => req<{ present: boolean; size: number }>("/api/cookies", { method: "DELETE" }),
  extractUrls: (text: string) =>
    req<{ urls: string[]; count: number; total: number; source: string }>("/api/extract-urls", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  getDownloadDir: () => req<{ path: string | null }>("/api/download-dir"),
  setDownloadDir: (path: string) => req<{ path: string | null }>("/api/download-dir", { method: "POST", body: JSON.stringify({ path }) }),
  autoSave: (job_ids: string[]) =>
    req<{
      ok: boolean;
      directory: string;
      saved_count: number;
      failed_count: number;
      results: Array<{
        job_id: string;
        saved: boolean;
        source?: string | null;
        destination?: string | null;
        bytes_copied?: number | null;
        error?: string | null;
      }>;
      message?: string | null;
    }>("/api/auto-save", { method: "POST", body: JSON.stringify({ job_ids }) }),
  downloadToken: (id: string) => req<{ token: string; expires_in: number }>(`/api/download-token/${id}`),
  downloadFile: async (id: string) => {
    const { token } = await req<{ token: string; expires_in: number }>(`/api/download-token/${encodeURIComponent(id)}`);
    const a = document.createElement("a");
    a.href = `/api/download/${encodeURIComponent(id)}?token=${encodeURIComponent(token)}`;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  },
  downloadZip: async (job_ids: string[]) => {
    const r = await fetch("/api/zip", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ job_ids }) });
    if (!r.ok) throw new Error("ZIP download failed.");
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "grabtube.zip";
    a.click();
    URL.revokeObjectURL(a.href);
  },
};
