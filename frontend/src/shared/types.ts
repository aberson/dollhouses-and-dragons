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

export type ViewMode = "per-child" | "party";
export type Difficulty = "gentle" | "medium" | "tricky";

export interface ApiError {
  error: { code: string; message: string };
}
