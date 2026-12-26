import type { JobRead } from "../lib/schemas";

export type JobState = JobRead;
export type QueueState = Record<string, JobState>;

export type QueueAction =
  | { type: "upsert_many"; jobs: JobRead[] }
  | { type: "progress"; job_id: string; status: string; percent: number; speed: string; eta: string; stage: string; error?: string; title?: string }
  | { type: "remove"; job_id: string }
  | { type: "clear_completed" };

export function queueReducer(state: QueueState, action: QueueAction): QueueState {
  switch (action.type) {
    case "upsert_many": {
      const next = { ...state };
      for (const j of action.jobs) next[j.id] = j;
      return next;
    }
    case "progress": {
      const cur = state[action.job_id];
      if (!cur) return state;
      return {
        ...state,
        [action.job_id]: {
          ...cur,
          status: action.status,
          percent: Math.max(0, Math.min(100, action.percent)),
          speed: action.speed,
          eta: action.eta,
          stage: action.stage,
          error: action.error ?? cur.error,
          title: action.title ?? cur.title,
        },
      };
    }
    case "remove": {
      const next = { ...state };
      delete next[action.job_id];
      return next;
    }
    case "clear_completed": {
      const next: QueueState = {};
      for (const [k, v] of Object.entries(state)) {
        if (!["done", "cancelled", "error"].includes(v.status)) next[k] = v;
      }
      return next;
    }
  }
}
