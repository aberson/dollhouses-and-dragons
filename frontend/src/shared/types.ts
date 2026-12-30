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

// --- REST shapes (plan section 6) ---------------------------------------------------------------

export type SessionStatus = "lobby" | "playing" | "ended";

// The optional "dungeon maker" seed (src/dnd/storage/sessions.py AdventureSeed).
export interface AdventureSeed {
  setting?: string | null;
  terrain?: string | null;
  inhabitants?: string | null;
  difficulty?: Difficulty | null;
  creature?: string | null;
}

// Session options (src/dnd/storage/sessions.py SessionOptions).
export interface SessionOptions {
  whisper: boolean;
  players: number;
  view_mode: ViewMode;
  picture_interval_s: number;
  seed?: AdventureSeed | null;
}

export interface CampaignSummary {
  id: string;
  name: string;
  sessions: number;
}

export interface Player {
  seat: string;
  label: string;
  character_id: string | null;
  name: string | null;
  avatar_image_id: string | null;
}

// The parts of the game state (section 3) the pages read so far.
export interface GameState {
  status: SessionStatus;
  version: number;
  players: Player[];
  scene: { title: string; detail: string };
  activity: { title: string; detail: string };
}

export interface SavedCharacter {
  character_id: string;
  name: string;
  avatar_url: string | null;
}

// GET /api/sessions/current (src/dnd/game/views.py build_parent_view).
export interface ParentView {
  campaign: { id: string; name: string };
  session: { id: string; name: string; options: SessionOptions };
  state: GameState;
  suggestions: unknown[];
  story_so_far: string;
  saved_characters: SavedCharacter[];
  // Seats (and "party") that have a live child token.
  paired_seats: string[];
}

export interface PairingCode {
  code: string;
  expires_at: string;
}

export interface PairResponse {
  token: string;
  seat: string;
}

export interface ChildSeat {
  seat: string;
  name: string | null;
  avatar_url: string | null;
}

export interface ChildActionSet {
  id: string;
  prompt: string;
  choices: string[];
  my_pick: number | null;
  quick: boolean;
}

// GET /api/child/view (src/dnd/game/views.py build_child_view, CHILD_VIEW_KEYS).
// tests/test_frontend_types.py compares these keys with the backend's, in order.
export interface ChildView {
  status: SessionStatus;
  version: number;
  view_mode: ViewMode;
  me: ChildSeat | null;
  party: ChildSeat[];
  scene_title: string;
  main_image_url: string | null;
  action_set: ChildActionSet | null;
  turn: { current_name: string; mine: boolean } | null;
}
