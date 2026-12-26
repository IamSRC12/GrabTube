import { z } from "zod";

/** Zod schemas shared for API validation (mirror of backend pydantic models). */
export const QualityVideo = z.enum(["Best available", "2160p", "1440p", "1080p", "720p", "480p", "360p"]);
export const QualityAudio = z.enum(["MP3 320", "MP3 256", "MP3 192", "MP3 128", "M4A"]);
export const Kind = z.enum(["video", "audio"]);

export const ProbeItemSchema = z.object({
  video_id: z.string(),
  url: z.string(),
  title: z.string(),
  uploader: z.string(),
  duration: z.number(),
  thumbnail: z.string(),
  heights: z.array(z.number()),
  playlist_title: z.string().default(""),
  playlist_index: z.number().default(0),
  estimated_sizes: z.record(z.number().nullable()),
});
export type ProbeItem = z.infer<typeof ProbeItemSchema>;

export const ProbeResponseSchema = z.object({
  items: z.array(ProbeItemSchema),
  errors: z.array(z.object({ url: z.string(), message: z.string() })),
});

export const JobReadSchema = z.object({
  id: z.string(),
  url: z.string(),
  video_id: z.string(),
  title: z.string(),
  uploader: z.string(),
  duration: z.number(),
  thumbnail: z.string(),
  kind: Kind,
  quality: z.string(),
  audio_bitrate: z.string(),
  video_only: z.boolean().default(false),
  status: z.string(),
  stage: z.string(),
  percent: z.number(),
  speed: z.string(),
  eta: z.string(),
  filesize: z.number(),
  saved_path: z.string().default(""),
  error: z.string(),
  attempts: z.number(),
  clip_start: z.number().nullable(),
  clip_end: z.number().nullable(),
});
export type JobRead = z.infer<typeof JobReadSchema>;

export const VIDEO_QUALITIES = QualityVideo.options;
export const AUDIO_QUALITIES = QualityAudio.options;
