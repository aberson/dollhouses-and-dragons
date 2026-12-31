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
  "suggestion_dismissed",
  "action_set_shown",
  "action_picked",
  "action_resolved",
  "action_reopened",
  "image_requested",
  "image_ready",
  "image_failed",
  "image_approved",
  "shelf_image_shown",
  "image_rejected",
  "encounter_started",
  "turn_advanced",
  "encounter_ended",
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

// Play text limits and the action set's button count, hand-mirrored from src/dnd/api/play.py
// PLAY_LIMITS (min_choices and max_choices come from src/dnd/game/events.py). tests/test_play.py
// compares them. One `key: number,` per line.
export const PLAY_LIMITS = {
  title: 80,
  name: 60,
  detail: 500,
  prompt: 200,
  choice: 80,
  outcome: 300,
  min_choices: 2,
  max_choices: 4,
} as const;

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

export interface CampaignStory {
  story_so_far: string;
  summary_pending: string | null;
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

export interface TitleDetail {
  title: string;
  detail: string;
}

export interface CastMember {
  name: string;
  detail: string;
}

// The action set on screen as the parent sees it (src/dnd/game/state.py _action_set_shown):
// every seat's pick, by seat ("party" on a shared screen).
export interface ParentActionSet {
  id: string;
  prompt: string;
  choices: string[];
  for_seat: string | null;
  picks: Record<string, number>;
  quick?: boolean;
}

// A picture waiting for the parent's approval (src/dnd/game/state.py _image_ready).
export interface ShelfPicture {
  shelf_id: string;
  title: string;
  url: string;
  created_at: string;
}

export interface PictureJob {
  description?: string;
  job_id: string;
  title: string;
  purpose: "scene" | "avatar" | "shelf";
  seat: string | null;
  requested_at: string;
  origin: "parent" | "timer";
}

export interface PendingImage {
  description?: string;
  title?: string;
  requested_at?: string;
  origin?: "parent" | "timer";
  image_id: string;
  purpose: "scene" | "avatar" | "shelf";
  seat: string | null;
}

// The parts of the game state (section 3) the pages read so far.
export interface Participant {
  kind: "seat" | "enemy";
  id: string;
}

export interface GameState {
  encounter?: { order: Participant[]; index: number } | null;
  status: SessionStatus;
  version: number;
  players: Player[];
  scene: TitleDetail;
  activity: TitleDetail;
  npcs: CastMember[];
  enemies: CastMember[];
  main_image_id: string | null;
  pending_images: PendingImage[];
  action_set: ParentActionSet | null;
  open_jobs: string[];
  jobs?: PictureJob[];
}

// The `images.pending` payload (src/dnd/ai/image_jobs.py publish_pending).
export interface ImagesPendingPayload {
  pending: PendingImage[];
}

// POST /api/sessions/{sid}/images/request (src/dnd/api/images.py).
export interface ImageRequestResponse {
  job_id: string;
  version: number;
}

// POST /api/sessions/{sid}/state (src/dnd/api/play.py StateBody).
export type StateOp =
  | "set_scene"
  | "set_activity"
  | "add_npc"
  | "remove_npc"
  | "add_enemy"
  | "remove_enemy";

export interface StateOpBody {
  op: StateOp;
  title?: string;
  name?: string;
  detail?: string;
}

// State-changing play routes answer with the last event's seq.
export interface VersionResponse {
  version: number;
}

export interface SavedCharacter {
  character_id: string;
  name: string;
  avatar_url: string | null;
}

export interface Suggestion {
  id: string;
  kind: SuggestionKind;
  title: string;
  detail: string;
  choices?: string[];
  seat?: string;
  expires_at: string;
}

// GET /api/sessions/current (src/dnd/game/views.py build_parent_view).
export interface ParentView {
  campaign: { id: string; name: string };
  session: { id: string; name: string; options: SessionOptions };
  state: GameState;
  rounds: Array<ParentActionSet & { result: "resolved" | "taken_down" | "replaced"; outcome: string; choice_index?: number | null; advanced?: boolean }>;
  undo_action_set_id: string | null;
  suggestions: Suggestion[];
  story_so_far: string;
  saved_characters: SavedCharacter[];
  // Seats (and "party") that have a live child token.
  paired_seats: string[];
  open_avatar_seats?: string[];
  child_views: Record<string, ChildView>;
  devices: Record<string, { paired: boolean; connected: boolean; last_seen: string | null }>;
  suggested_set?: { prompt: string; choices: string[] } | null;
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
  turn: { current_name: string; mine: boolean; party_seat?: string } | null;
}
