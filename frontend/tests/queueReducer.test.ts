import { describe, expect, it } from "vitest";
import { queueReducer, type QueueState } from "../src/state/queueReducer";
import type { JobRead } from "../src/lib/schemas";

const job = (over: Partial<JobRead> = {}): JobRead => ({
  id: "a", url: "https://youtu.be/x", video_id: "x", title: "T", uploader: "",
  duration: 60, thumbnail: "", kind: "video", quality: "1080p", audio_bitrate: "192",
  status: "queued", stage: "downloading", percent: 0, speed: "", eta: "",
  filesize: 0, error: "", attempts: 0, saved_path: "", video_only: false, clip_start: null, clip_end: null, ...over,
});

describe("queueReducer", () => {
  it("enqueues and upserts jobs", () => {
    const s = queueReducer({}, { type: "upsert_many", jobs: [job(), job({ id: "b", title: "B" })] });
    expect(Object.keys(s)).toHaveLength(2);
    const s2 = queueReducer(s, { type: "upsert_many", jobs: [job({ id: "a", percent: 50 })] });
    expect(s2["a"].percent).toBe(50);
  });

  it("applies live progress and clamps percent", () => {
    const s: QueueState = { a: job() };
    const next = queueReducer(s, { type: "progress", job_id: "a", status: "downloading", percent: 142, speed: "1MB/s", eta: "3s", stage: "downloading" });
    expect(next["a"].percent).toBe(100);
    expect(next["a"].speed).toBe("1MB/s");
  });

  it("ignores progress for unknown jobs", () => {
    const s: QueueState = {};
    expect(queueReducer(s, { type: "progress", job_id: "zzz", status: "downloading", percent: 10, speed: "", eta: "", stage: "downloading" })).toBe(s);
  });

  it("clears only completed rows", () => {
    const s: QueueState = {
      a: job({ id: "a", status: "done" }),
      b: job({ id: "b", status: "error" }),
      c: job({ id: "c", status: "downloading" }),
    };
    const next = queueReducer(s, { type: "clear_completed" });
    expect(Object.keys(next)).toEqual(["c"]);
  });

  it("removes a single job", () => {
    const s: QueueState = { a: job(), b: job({ id: "b" }) };
    expect(Object.keys(queueReducer(s, { type: "remove", job_id: "a" }))).toEqual(["b"]);
  });
});
