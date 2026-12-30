// Hand-mirrored from src/dnd/game/events.py. tests/test_frontend_types.py compares these lists
// with the backend's, in order, so they cannot drift. Keep one quoted name per line.

export const EVENT_TYPES = [
  "session_started",
  "player_added",
  "character_set",
  "avatar_approved",
  "scene_set",
  "activity_set",
  "npc_added",
  "enemy_added",
  "npc_removed",
  "enemy_removed",
  "suggestion_offered",
  "suggestion_approved",
  "action_set_shown",
  "action_picked",
  "action_resolved",
  "image_requested",
  "image_ready",
  "image_failed",
  "image_approved",
  "image_rejected",
  "steer_note",
  "session_ended",
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

export const SUGGESTION_KINDS = [
  "scene",
  "activity",
  "npc",
  "enemy",
  "action_set",
  "character",
] as const;

export type SuggestionKind = (typeof SUGGESTION_KINDS)[number];

// Hand-mirrored from src/dnd/ws/topics.py (the Topic enum, plan section 6 order).
// tests/test_ws.py compares this list with the backend's, in order. One quoted name per line.
export const TOPICS = [
  "session.state",
  "transcript",
  "suggestions",
  "images.pending",
  "picks",
  "notices",
] as const;

export type Topic = (typeof TOPICS)[number];

// The `notices` payload, hand-mirrored from src/dnd/ws/topics.py (NoticeLevel, NoticeSource).
// tests/test_ws.py compares both lists with the backend's, in order. One quoted name per line.
export const NOTICE_LEVELS = [
  "info",
  "warn",
] as const;

// "pairing": pairing codes were cancelled after repeated wrong codes.
export const NOTICE_SOURCES = [
  "text",
  "image",
  "mic",
  "pairing",
] as const;

export type NoticeLevel = (typeof NOTICE_LEVELS)[number];
export type NoticeSource = (typeof NOTICE_SOURCES)[number];

export interface NoticePayload {
  level: NoticeLevel;
  source: NoticeSource;
  message: string;
}

export type ViewMode = "per-child" | "party";
export type Difficulty = "gentle" | "medium" | "tricky";

export interface ApiError {
  error: { code: string; message: string };
}
