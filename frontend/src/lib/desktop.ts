// frontend/src/lib/desktop.ts
export interface DesktopApi {
  is_desktop?: () => Promise<boolean>;
  app_version?: () => Promise<string>;
  get_default_download_dir?: () => Promise<string>;
  pick_folder?: (initial?: string | null) => Promise<string | null>;
  open_path?: (path: string) => Promise<boolean>;
  reveal_in_explorer?: (path: string) => Promise<boolean>;
}

declare global {
  interface Window {
    pywebview?: {
      api?: DesktopApi;
    };
  }
}

export async function getDesktopApi(timeoutMs = 0): Promise<DesktopApi | null> {
  if (typeof window === "undefined") return null;
  if (window.pywebview?.api) return window.pywebview.api;
  if (timeoutMs <= 0) return null;

  return new Promise((resolve) => {
    let settled = false;
    const finish = (api: DesktopApi | null) => {
      if (settled) return;
      settled = true;
      window.removeEventListener("pywebviewready", onReady);
      window.clearTimeout(timer);
      resolve(api);
    };
    const onReady = () => finish(window.pywebview?.api ?? null);
    const timer = window.setTimeout(() => finish(window.pywebview?.api ?? null), timeoutMs);
    window.addEventListener("pywebviewready", onReady, { once: true });
  });
}
