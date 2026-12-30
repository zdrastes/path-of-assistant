import { serverText, translate } from "./translate";

export type ModelMode = "auto" | "fast" | "deep";
export type SourcesMode = "wiki_only" | "full";

export interface ModelOption {
  id: string;
  label: string;
}

export async function fetchAvailableModels(cli: string): Promise<{ models: ModelOption[] }> {
  const res = await fetch(`${API_BASE}/api/models?cli=${encodeURIComponent(cli)}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch models (${res.status})`);
  }
  return res.json();
}

export interface SourceCitation {
  title: string;
  url: string;
  domain: string;
}

export interface UsageStats {
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
}

export interface ChatMessagePayload {
  role: "user" | "assistant";
  content: string;
}

export interface ParsedPoEItem {
  item_class?: string;
  rarity?: string;
  name?: string;
  base_type?: string;
  item_level?: number;
  quality?: number;
  sockets?: number;
  rune_mods?: string[];
  dps?: {
    physical_dps: number;
    elemental_dps: number;
    chaos_dps: number;
    total_dps: number;
    attacks_per_second: number;
    critical_hit_chance_pct?: number;
    fire_dps?: number;
    cold_dps?: number;
    lightning_dps?: number;
  };
  defences?: Record<string, number>;
  resistances?: Record<string, number>;
  highlights?: Record<string, number>;
  mods?: string[];
}

export interface CharacterMemory {
  class_name: string;
  ascendancy: string;
  level_or_stage: string;
  main_skills: string[];
  equipped_items: ParsedPoEItem[];
  passive_nodes: string[];
  notes: string;
}

export interface SessionSummary {
  id: string;
  title: string;
  env_key: string;
  env_title: string;
  has_build?: boolean;
  character_memory: CharacterMemory;
  created_at: number;
  updated_at: number;
}

/** An item pasted into the chat, compared with the session's build. */
export interface ChatComparison {
  raw_text: string;
  comparison: OverlayComparisonResult;
}

export interface StoredMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: SourceCitation[];
  comparisons?: ChatComparison[];
  passive_plan?: PassivePlan | null;
  statuses?: string[];
  created_at: number;
}

export interface SessionDetail extends SessionSummary {
  messages: StoredMessage[];
  loaded_build?: MobalyticsBuild | null;
}

export interface MobalyticsItem {
  base_type?: string;
  slot: string;
  slot_label: string;
  name: string;
  slug: string;
  item_class: string;
  is_unique: boolean;
  rarity: string;
  icon_url: string;
  stats: string[];
  modifiers: string[];
  runes: string[];
  /** What the socketed runes grant (PoB2 imports); these lines are also in `modifiers`. */
  rune_mods?: string[];
  /** Number of rune sockets (PoB2 imports). */
  sockets?: number;
}

export interface MobalyticsSkill {
  name: string;
  icon_url: string;
  gem_icon_url: string;
  level?: number | null;
  quality?: number | null;
  supports: { name: string; icon_url: string; level?: number | null; quality?: number | null }[];
}

export interface MobalyticsPassives {
  total_selected: number;
  selected_ids: string[];
  keystones: { id?: string; name: string; stats: string[] }[];
  notables: { id?: string; name: string; stats: string[] }[];
  /** PoB2 imports: ids of "+5 to any Attribute" nodes by the attribute picked for them. */
  attribute_overrides?: Record<string, string[]>;
  /** PoB2 imports: passives taken with weapon set points, by set number ("1"-"3"). */
  weapon_set_nodes?: Record<string, string[]>;
  /** PoB2 imports: the set whose passives count in `selected_ids`. */
  active_weapon_set?: number;
  /** PoB2 imports: jewels socketed in the tree. */
  jewels?: (MobalyticsItem & { node_id?: string })[];
}

export interface MobalyticsVariant {
  id: string;
  title: string;
  items: MobalyticsItem[];
  /** PoB2 imports: the weapons of weapon sets 2 and 3. */
  swap_items?: MobalyticsItem[];
  /** PoB2 imports: the weapon set (1-3) PoB2 calculates with. */
  weapon_set?: number;
  skills: MobalyticsSkill[];
  gem_requirements?: { str?: number; dex?: number; int?: number };
  passives: MobalyticsPassives;
}

export interface TreeLayoutNode {
  id: string;
  x: number;
  y: number;
  t: "keystone" | "notable" | "jewel" | "start" | "small";
  n: string;
  /** Official localized node name when UI language is non-English */
  ln?: string;
  s: string[];
}

export interface GemDetail {
  name: string;
  localized_name?: string | null;
  support: boolean;
  tags: string;
  weapon?: string;
  description: string;
  effects: string[];
}

export interface TreeLayoutData {
  version: string;
  nodes: TreeLayoutNode[];
  edges: [string, string][];
}

export interface PoBCalculatedStats {
  offence?: {
    dps?: number | null;
    dps_source?: string;
    /** DPS with Barrage off, only when PoB2 counts its repeats in `dps`. */
    dps_without_barrage?: number;
    full_dps?: number | null;
    combined_dps?: number | null;
    total_dps?: number | null;
    average_hit?: number | null;
    speed?: number | null;
    crit_chance?: number | null;
    crit_multiplier?: number | null;
    hit_chance?: number | null;
  };
  defence?: {
    life?: number | null;
    life_unreserved?: number | null;
    energy_shield?: number | null;
    runic_ward?: number | null;
    mana?: number | null;
    mana_unreserved?: number | null;
    spirit?: number | null;
    spirit_unreserved?: number | null;
    armour?: number | null;
    evasion?: number | null;
    block_chance?: number | null;
    ehp?: number | null;
    phys_max_hit?: number | null;
    fire_max_hit?: number | null;
    cold_max_hit?: number | null;
    lightning_max_hit?: number | null;
    chaos_max_hit?: number | null;
  };
  resistances?: {
    fire?: number | null;
    fire_overcap?: number | null;
    cold?: number | null;
    cold_overcap?: number | null;
    lightning?: number | null;
    lightning_overcap?: number | null;
    chaos?: number | null;
    chaos_overcap?: number | null;
  };
  attributes?: {
    str?: number | null;
    dex?: number | null;
    int?: number | null;
  };
  movement_speed_mod?: number | null;
  raw?: Record<string, number>;
}

export interface PoBConfigSummary {
  title?: string;
  resistance_penalty?: number | string | null;
  enemy_level?: number | null;
  enemy_is_boss?: string | null;
  inputs?: Record<string, unknown>;
}

export interface MobalyticsBuild {
  synced_at?: number;
  local_saved_at?: number;
  /** PoB2 imports: the stored PoB2 file of this build */
  /** The skill all DPS numbers of the build are for. */
  main_skill?: string;
  /** Set when the main skill selected in PoB2 deals no damage and the app calculates with another one. */
  auto_main_skill?: { skill: string; selected: string };
  pob_xml_path?: string;
  url: string;
  title: string;
  author: string;
  tags: string[];
  guide_notes: string;
  class_name?: string;
  ascendancy?: string;
  level?: string;
  pob_stats?: PoBCalculatedStats;
  pob_config?: PoBConfigSummary;
  variants: MobalyticsVariant[];
  cached?: boolean;
  session?: SessionDetail;
  /** Items equipped from the overlay or the chat since the last PoB2 import (PoB2 builds only). */
  local_changes?: OverlayLocalChange[];
  /** Refresh PoB2 only: how many local changes the refreshed build replaced. */
  replaced_local_changes?: number;
}

export interface AttachedBuildElement {
  kind: "item" | "skill" | "passive";
  name: string;
  subtitle: string;
  icon_url?: string;
  data: Record<string, unknown>;
}

export interface CraftRisk {
  base:number; cost:number; exposure:number; coverage:number; risk:"low"|"moderate"|"high";
  zero:number; required?:number; half?:number; retained?:number; miss?:number; observed?:number;
}
export interface CraftBranch {
  goal:number; chance:number; unit:string|null; cost:number; sell:number|null; net:number;
  children:CraftBranch[]; omitted:number;
}
export interface PricedCraft {
  risk?:CraftRisk;
  coverage?: number; profit_chance?: number; investment?: number;
  outcomes?: {goal: number; other?: number | null; price: number; probability: number; peers: number}[];
  other?: number | null;
  age?: number;
  goal: number; method: number; probability: number; price: number; peers: number; ev: number;
  estimated?: boolean; miss?: number; wins?: number;
}

export interface CraftSimulation {
  pool?: {p:number;s:number;rarity:string;tiers:Record<number,[string,string,number]>; groups:[string,string,number][];costs:Record<string,number>};
  tree?: {reason:string}|{risk?:CraftRisk; branches?:CraftBranch[]; omitted?:number; depth?:number; states?:number; base:number;cost:number;ev:number;revenue:number;coverage:number;estimated:boolean;
    steps:{unit:string;cost:number;goal:number;chance:number;ask?:number;peers:number;alternatives:number}[]};
  window?: {low: number; high: number; estimated: boolean};
  brain_checked?: number;
  example?: { goal: number; method: number; probability: number | null };
  item_level: number;
  limited: boolean;
  base?: number | null;
  goals: { side: "Prefix" | "Suffix"; label: string; tier: number; level: number; paths: [number, number | null][];
    brain?: { weight: number; confidence: string } }[];
  methods: { units: string[]; cost?: number; complete: boolean; destructive: boolean; floor?: number }[];
  opportunity?: { goal: number; method: number; probability: number; price: number; miss: number; wins: number; misses: number; ev: number };
  preferred?: PricedCraft;
  ranked?: PricedCraft[];
  estimated?: boolean;
}

export interface SpecialCrafts {
  base?: number;
  mods: string[];
  fracture?: { chance: number; cost: number | null };
  vaal?: { targets: string[]; cost: number | null };
  catalysts?: {
    unit: string; count: number | null; cap: number; change: boolean;
    affected: string[]; each: number | null; cost: number | null;
  }[];
  essences?: {
    name: string; side: "Prefix" | "Suffix"; target: string;
    paths: { scope: "Prefix" | "Suffix" | null; risks: number[]; cost: number | null }[];
  }[];
}

export interface AbyssInfo {
  mods:{label:string; side?:string; tier?:number}[]; reset:string[]; uncertain?:boolean; full?:boolean; base?:number;
  goals:{side:string;level:number;weight:number;label:string}[];
  routes:{name:string;echo:boolean;floor:number;cost:number|null;weights:number;units:{id:string;price?:number}[]}[];
}
export type CraftOutcome = {base:string;material:string;cost:number;sold:number;revenue:number;baseline:number|null;hours:number;profit:number|null};
export interface CraftResult {
  alternatives?: import("./craftAlternatives").Alternatives;
  market_limit?:boolean;
  review?: {
    level?:number; prefixes?:number; suffixes?:number; known:number; missing:number|null; estimates:number;
    versions?:string[];
    methods:{name:string; state:"available"|"blocked"|"unverified"; reason?:string; variants:number; cost:number|null; irreversible:boolean}[];
    distribution:{method:number;top:[number,number][];rest:number}[];
  };
  outcomes?: CraftOutcome[];
  abyss?: AbyssInfo;
  league?: string;
  source?: { base: string; level: number; rarity: string; mods: string[]; name?:string; implicit?:string[]; sockets?:number; runes?:string[]; budget_key?:string; signature?: string|null };
  trend?: MarketTrend | null;
  archive_age?: number;
  estimated?: boolean;
  focus?: { error?: string | null; count: number };
  excluded_traits?: number; excluded_slots?: number; peer_bases?: number;
  saved_age?: number;
  saved_rates?: boolean;
  preview?: { label: string; tier: number; unit: string; probability: number | null; complete: boolean };
  equipment?: EquipmentSummary;
  special?: SpecialCrafts | null;
  simulator?: CraftSimulation;
  demand?: "low" | "medium" | "high" | "unknown";
  slots?: { prefixes: number; suffixes: number };
  replacements?: {
    side: "Prefix" | "Suffix";
    count: number;
    all_count: number;
    remove: string;
    strong: boolean;
    risks: string[];
    complete: boolean;
    target?: string;
    chance?: number;
    plain_chance?: number;
    cost?: number;
    plain_cost?: number;
    divines?: number;
    price?: number;
    peers?: number;
    minimum?: string;
    ev?: number;
    plain_ev?: number;
    risk?:CraftRisk; plain_risk?:CraftRisk;
  }[];
  action: "list" | "craft" | "hold" | "vendor";
  price?: string | null;
  evidence?: string | null;
  complete: boolean;
  retry: number;
  routes: {
    risk?:CraftRisk;
    unit: "aug" | "regal" | "transmute" | "alch" | "exalted";
    target?: string;
    cost?: number | null;
    chance?: number | null;
    profit_chance?: number;
    hit?: number;
    price?: number;
    count?: number;
    issue?: string;
    net?: number;
    ev?: number;
  }[];
}

export type StreamEvent =
  | { type: "meta"; model: string; route_reason: string }
  | { type: "status"; tool: string; label: string }
  | { type: "token"; text: string; craft_result?: CraftResult | null }
  | { type: "citations"; sources: SourceCitation[] }
  | { type: "comparisons"; comparisons: ChatComparison[] }
  /** The assistant used the respec helper for this answer */
  | { type: "passive_plan"; plan: PassivePlan }
  | { type: "session_updated"; session: SessionSummary }
  /** The assistant equipped the compared item during this turn: the session build changed. */
  | {
      type: "build_updated";
      session_id: string;
      loaded_build: MobalyticsBuild;
      character_memory: CharacterMemory;
    }
  | { type: "done"; usage: UsageStats }
  /** `sign_in`: the CLI has no Google account yet */
  | { type: "error"; message: string; sign_in?: boolean };

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "";

export async function listSessions(): Promise<SessionSummary[]> {
  const res = await fetch(`${API_BASE}/api/sessions`);
  if (!res.ok) throw new Error(`Failed to list sessions (${res.status})`);
  const data = await res.json();
  return data.sessions || [];
}

export async function createSession(
  title = "New Build Session",
  character_memory?: Partial<CharacterMemory>,
  env_key = "general",
  env_title = "General"
): Promise<SessionDetail> {
  const res = await fetch(`${API_BASE}/api/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, character_memory, env_key, env_title }),
  });
  if (!res.ok) throw new Error(`Failed to create session (${res.status})`);
  return res.json();
}

export async function getSession(sessionId: string): Promise<SessionDetail> {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}`);
  if (!res.ok) throw new Error(`Failed to load session (${res.status})`);
  return res.json();
}

export async function updateSession(
  sessionId: string,
  patch: { title?: string; character_memory?: CharacterMemory }
): Promise<SessionDetail> {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  if (!res.ok) throw new Error(`Failed to update session (${res.status})`);
  return res.json();
}

export async function deleteSession(sessionId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/sessions/${sessionId}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`Failed to delete session (${res.status})`);
}

export async function parsePoE2Items(rawText: string): Promise<ParsedPoEItem[]> {
  const res = await fetch(`${API_BASE}/api/parse-item`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ raw_text: rawText }),
  });
  if (!res.ok) {
    throw new Error(`Failed to parse item (${res.status})`);
  }
  const data = await res.json();
  return data.items || [];
}

export async function getPassiveTreeLayout(
  className: string,
  ascendancy: string,
  lang = "en"
): Promise<TreeLayoutData> {
  const params = new URLSearchParams({ class_name: className, ascendancy });
  if (lang && lang !== "en") params.set("lang", lang);
  const res = await fetch(`${API_BASE}/api/passive-tree/layout?${params}`);
  if (!res.ok) throw new Error(`Failed to load passive tree layout (${res.status})`);
  return res.json();
}

export async function localizeGameText(
  lang: string,
  names: string[],
  stats: string[]
): Promise<{ names: Record<string, string>; stats: Record<string, string> }> {
  if (!lang || lang === "en" || (names.length === 0 && stats.length === 0)) {
    return { names: {}, stats: {} };
  }
  const res = await fetch(`${API_BASE}/api/i18n/localize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lang, names, stats }),
  });
  if (!res.ok) return { names: {}, stats: {} };
  return res.json();
}

export async function getGemDetails(
  names: string[],
  lang = "en"
): Promise<Record<string, GemDetail>> {
  if (names.length === 0) return {};
  const res = await fetch(`${API_BASE}/api/gems/details`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ names, lang }),
  });
  if (!res.ok) return {};
  const data = (await res.json()) as { gems?: Record<string, GemDetail> };
  return data.gems ?? {};
}

export async function syncLocalPoB2Build(
  sessionId?: string | null,
  filePath?: string | null
): Promise<MobalyticsBuild> {
  const res = await fetch(`${API_BASE}/api/pob/sync-local`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId || null, file_path: filePath || null, refresh_current: !!sessionId && !filePath }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `Error (${res.status})` }));
    throw new Error(err.detail || `Failed to refresh local PoB2 build (${res.status})`);
  }
  return res.json();
}

export async function importPoB2Build(
  codeOrUrl: string,
  sessionId?: string | null
): Promise<MobalyticsBuild> {
  const res = await fetch(`${API_BASE}/api/pob/import`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code_or_url: codeOrUrl, session_id: sessionId || null }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `Error (${res.status})` }));
    throw new Error(err.detail || `Failed to import PoB2 character (${res.status})`);
  }
  return res.json();
}

export async function parseMobalyticsBuild(
  url: string,
  sessionId?: string | null
): Promise<MobalyticsBuild> {
  const res = await fetch(`${API_BASE}/api/mobalytics/parse`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, session_id: sessionId || null }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `Error (${res.status})` }));
    throw new Error(err.detail || `Failed to load Mobalytics build (${res.status})`);
  }
  return res.json();
}

/** End a turn on the server. Aborting the stream alone leaves it running so its reply is saved. */
export async function stopChatTurn(turnId: string): Promise<void> {
  await fetch(`${API_BASE}/api/chat/stop/${encodeURIComponent(turnId)}`, { method: "POST" }).catch(
    () => {}
  );
}

export interface CraftSpec {
  detailed: boolean;
  mode: "new" | "improve" | "profit";
  item: string;
  budget: string;
  language: string;
}

export async function streamChat(
  messages: ChatMessagePayload[],
  mode: ModelMode,
  sourcesMode: SourcesMode,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
  sessionId?: string | null,
  attachedElements?: AttachedBuildElement[],
  loadedBuildContext?: Record<string, unknown> | null,
  images?: string[],
  turnId?: string,
  craft?: CraftSpec
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      messages,
      mode,
      sources_mode: sourcesMode,
      session_id: sessionId || null,
      attached_elements: attachedElements && attachedElements.length > 0 ? attachedElements : null,
      loaded_build: loadedBuildContext || null,
      images: images && images.length > 0 ? images : null,
      turn_id: turnId || null,
      craft,
    }),
    signal,
  });

  if (!res.ok || !res.body) {
    const errText = await res.text().catch(() => "Unknown server error");
    onEvent({ type: "error", message: `API error (${res.status}): ${errText}` });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";

    for (const part of parts) {
      const line = part
        .split("\n")
        .find((l) => l.startsWith("data: "));
      if (!line) continue;
      const jsonStr = line.slice(6).trim();
      if (!jsonStr) continue;
      try {
        const parsed = JSON.parse(jsonStr) as StreamEvent;
        onEvent(parsed);
      } catch {
        // Ignore partial or malformed SSE lines
      }
    }
  }
}

export interface ClientLogState {
  found: boolean;
  log_path: string;
  zone: string;
  area_id: string;
  area_level?: number | null;
  character_name: string;
  character_class: string;
  character_level?: number | null;
  last_event_at: string;
  updated_at: number;
  recent_zones: { zone: string; area_level?: number | null; timestamp: string }[];
}

export interface OverlayPreferences {
  comparison_session_id?: string;
  show_mini_hud: boolean;
  auto_compare_clipboard: boolean;
  auto_hide_outside_poe2: boolean;
  opacity: number;
  click_through: boolean;
}

export interface ResistanceImpact {
  element: "fire" | "cold" | "lightning" | "chaos";
  label: string;
  current: number;
  overcap: number;
  delta: number;
  projected: number;
  projected_uncapped: number;
  status: "drops_below_cap" | "reaches_cap" | "gain" | "loss" | "neutral";
}

/** Exact before/after character stats from equipping the item in the user's own PoB2. */
export interface OverlayCharacterImpact {
  source: "PoB2";
  pob_slot: string;
  slot: string | null;
  dps_stat: string;
  dps_label: string;
  attack_unavailable?: boolean;
  weapon?: {
    before: string | null; after: string | null; changed: boolean;
    lost_offhand?: string | null; supports: string[]; rejected: string[];
    short: Record<string, { has: number; needed: number }>;
    rows: { name: string; before: number | null; after: number | null }[];
  };
  dps_before: number | null;
  dps_after: number | null;
  dps_pct: number | null;
  /** The same swap with Barrage off, only when PoB2 counts its repeats in the DPS. */
  dps_before_without_barrage?: number;
  dps_after_without_barrage?: number;
  life_before?: number;
  life_after?: number;
  energy_shield_before?: number;
  energy_shield_after?: number;
  runic_ward_before?: number;
  runic_ward_after?: number;
  ehp_before?: number;
  ehp_after?: number;
  resistances: Record<string, { before: number; after: number }>;
  /** Mod lines PoB2 could not read; they are left out of the numbers. */
  unsupported?: string[];
  /** True when the item came from a non-English client and was translated for PoB2. */
  translated?: boolean;
}

/** Why a comparison has no PoB2 character result. `code` is stable; `message` is shown on the card. */
export interface OverlayCharacterUnavailable {
  code:
    | "pob2_not_installed"
    | "no_build"
    | "not_pob2_build"
    | "no_pob2_snapshot"
    | "pob2_build_unreadable"
    | "pob2_item_unreadable"
    | "pob2_slot_mismatch"
    | "no_jewel_socket"
    | "engine_paused"
    | "translation_failed";
  message: string;
  /** The underlying error text (PoB2's or the translator's), when there is one. */
  detail?: string;
  /** engine_paused only: seconds until PoB2 is tried again. */
  retry_in_s?: number;
}

/** How a non-English item was turned into the English text PoB2 read. */
export interface OverlayTranslationInfo {
  source: "game_data" | "ai_cli";
  cached: boolean;
  /** Set when the weapon base type was changed to match the damage the item shows. */
  note?: string;
}

/** An item equipped into the session build from the overlay or the chat (not saved in PoB2). */
export interface OverlayLocalChange {
  slot: string;
  slot_label: string;
  pob_slot: string;
  item: string;
  replaced: string | null;
  /** Unix time in seconds. */
  at: number;
}

/** Whether the item suits some other build than the loaded one. Tiers are PoB2's; the rest is a rule of thumb. */
export interface OverlayItemValue {
  verdict: "keep" | "check" | "sell";
  reason:
    | "together" | "some" | "top_level" | "no_damage" | "no_speed" | "scattered" | "few_good" | "unique";
  fits: ("spell" | "physical_attack" | "elemental_attack" | "minion" | "trap" | "mana" | "any")[];
  /** Tier 1 is the best; null when PoB2's data cannot tell. */
  mods: { lines: string[]; type: string | null; tier: number | null; tiers: number | null; good: boolean; fits: boolean }[];
  /** The user has the live price check on. */
  price_check: boolean;
}

/** Live asking prices of similar items, or `error` with a `message`. */
export interface ItemPriceResult {
  incompatible?: number;
  retry_after_seconds?: number;
  screened?: number;
  refined_from?: number;
  broad?: boolean;
  reference_issue?: "lower_quotes" | "missing_rates" | "weak_sellers";
  lower_quotes?: { currency: string; min: number; max: number; count: number };
  error?: string;
  message?: string;
  url?: string;
  league?: string;
  quick_sale?: { amount: number; currency: string } | null;
  targets?: { quick: number; market: number; patient: number; currency: string } | null;
  plans?: Partial<Record<"quick" | "market" | "patient", {
    amount: number; currency: string; discount?: number;
    /** Value in the sample currency, or in the market quote's currency for a calculated discount. */
    equivalent?: number;
  }>>;
  liquidity?: {
    level: "high" | "medium" | "low" | "unknown";
    reason: "competition" | "recent" | "old" | "mixed" | "insufficient";
  };
  quote_basis?: {merged:string[]; times:Record<string,number>};
  converted?: boolean;
  exchange?: { amount: number; currency: string };
  total?: number;
  price?: { currency: string; min?: number; median: number; max?: number; listings: number } | null;
  cheapest_price?: { amount: number; currency: string } | null;
  excluded_traits?: number; excluded_slots?: number; peer_bases?: number;
  saved_age?: number;
  similar?: "range" | "fewer";
  reliability?: { low_confidence: boolean; partial: boolean; mixed_currency: boolean;
    sellers?: number; duplicates?: number; anonymous?: number };
}

export interface RollComparison {
  line: string;
  own: number;
  median: number;
  count: number;
}

export type SaleTier = "quick" | "market" | "patient";
export type PriceCheck = {at:number;market:number;stage:number;cheaper?:number|null;count?:number|null};
export type MerchantReceipt = {
  checks?: PriceCheck[];
  name: string; base: string; league: string; sold: number; elapsed: number | null;
  amount: number; currency: string; changed: boolean;
  outcome_24?: string;
  approximate_elapsed?: number; first_seen?: number; indexed?: number | null;
  anchor?: {ex:number; at:number; source:string; suggested?:{amount:number;currency:string}};
  mods?: string[]; level?: number | null; sockets?: number | null; visible?: boolean;
  prices?: { at: number; amount: number; currency: string }[];
};
export type MerchantState = {
  history_partial?: boolean; listings_partial?: boolean;
  listings_at?:number;
  monitor?:{status:string;checked?:number;received:number;blocked?:number;next:number;history_error?:string;listing_error?:string;
    version?:string;target?:string;current?:boolean;reload_failed?:boolean;reloaded?:number};
  linked: boolean; paired: boolean; synced: number | null; league: string | null; partial: boolean; sales: MerchantReceipt[];
};
export async function merchantRequest(action: "recheck" | "read" | "connect" | "unlink" | "erase") {
  const suffix = action === "recheck" ? "/recheck" : action === "connect" ? "/connect" : action === "erase" ? "?erase=true" : "";
  const res = await fetch(`${API_BASE}/api/overlay/merchant${suffix}`, {
    method: action === "read" ? "GET" : action === "connect" || action === "recheck" ? "POST" : "DELETE", cache: "no-store",
  });
  if (!res.ok) throw new Error("merchant");
  return res.json();
}

export type SaleOutcome = {
  status: "sold" | "unsold" | "removed";
  amount?: number;
  currency?: string;
  hours?: number;
};

export interface MarketTrend {
  at: number; median: number; changes: Record<string, number>; samples: number;
}

export interface EquipmentSummary {
  own: Record<string, number>;
  minimum: Record<string, number>;
  medians: Record<string, number>;
  implicit: string[];
  empty?: number | null;
  alternative?: { base: string; price: number };
  rune?: { name: string; effect: string; level: number; cost?: number | null; target?: number;
    median?: number; count?: number; margin?: number; break_even?: number; url?: string | null } | null;
  forge?: { base: string; changes: Record<string, [number, number]>; url?: string | null };
}

export interface MarketOffer {
  base?: string; amount: number; currency: string; listed?: number; ex?: number;
  values: Record<string,number>; reference?: number; peers?: number;
}
export interface WatchDelta {added:number;gone:number;changed:number;cheaper:number;seconds:number;sampled:boolean}
export interface PriceDeskData {
  trackable?:boolean; changes?:WatchDelta;
  token: string; base?: string; required: string[]; own: Record<string,number>; rows: MarketOffer[];
  options: {key?: string; value?: number; line?: string; active: boolean}[];
}

export interface ItemSale {
  archive_status?: "empty" | "league" | "unavailable";
  price_reason?: {local: boolean; sellers: number; count: number; alternatives: number;
    sales: number; wide: boolean; age?: number | null; weak: boolean; ex?: number | null; previous_ex?: number | null};
  timing?: import("./appraisalTimings").TimingStart;
  journal_id?: string;
  revision?: number;
  scout?: { ex: number; at: number; league: string };
  refining?: boolean;
  prediction?: {
    low: number; median: number; high: number; count: number;
    receipts_only?: boolean; age?: number; bases?: number; relaxed?: boolean; exact_cache?: boolean; from_live?: boolean;
    sales?: number; trials?: number;
    catboost?: boolean;
    confidence: "low" | "medium";
    effects: { stat: string; delta: number; count: number }[];
    unknown?: string[];
  };
  desk?: PriceDeskData;
  equipment?: EquipmentSummary;
  trend?: MarketTrend | null;
  margin?: number;
  outlook?: {
    horizons?: Partial<Record<SaleTier, Record<string,{wins:number; n:number; probability:number|null}>>>;
    imported?: number;
    personal?: {sales:number; other_bases:number; converted:number; missed:number; weight:number; changed:boolean; price_model:boolean; methods?:string[]};
    tiers: Partial<Record<SaleTier, {
      chance: "high" | "medium" | "low" | "unknown";
      cheaper: number; stronger: number; wins: number; trials: number;
      probability?: number; model?: boolean; revenue24?: number; revenue_unit?: string;
    }>>;
    optimized?: boolean;
    pick?: SaleTier | null;
    after?: SaleTier | null;
    reason: "stronger" | "stale" | "crowded" | "fit" | "past" | "normal" | "trial" | "floor";
    compared: number; dated: number; old: number; sample: number;
  };
  pending: boolean;
  rates_pending?: boolean;
  destination?: "vendor" | "market" | "check";
  decision: "list" | "skip" | "check";
  ai: boolean;
  explanation?: string;
  market?: ItemPriceResult;
  comparisons?: RollComparison[];
  craft?: {
    status: "promising" | "limited" | "check" | "full" | "locked" | "unique" | "unknown" | "base";
    prefixes?: number;
    suffixes?: number;
  };
}

export interface SaleHistoryEntry {
  outcome?: SaleOutcome;
  at: number;
  name: string;
  base: string;
  sale: ItemSale;
  value?: OverlayItemValue | null;
}

export async function getSaleHistory(signal: AbortSignal): Promise<SaleHistoryEntry[]> {
  const res = await fetch(`${API_BASE}/api/overlay/sale-history`, { cache: "no-store", signal });
  if (!res.ok) throw new Error("Cannot read appraisal history");
  return (await res.json()).entries;
}

export async function saveSaleOutcome(at: number, outcome?: SaleOutcome): Promise<void> {
  const res = await fetch(`${API_BASE}/api/overlay/sale-history/outcome`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ at, ...(outcome ?? { status: "reset" }) }),
  });
  if (!res.ok) throw new Error("Cannot save sale outcome");
}

export async function clearSaleHistory(): Promise<void> {
  const res = await fetch(`${API_BASE}/api/overlay/sale-history`, { method: "DELETE" });
  if (!res.ok) throw new Error("Cannot clear appraisal history");
}

/** One socket of the passive tree a jewel was tried in. Percentages compare with the build as it is now. */
export interface OverlayJewelSocket {
  /** "jewel:<node id>", for `slot_override`. */
  slot: string;
  /** Passive points up to and with the socket; 0 when it is already allocated. */
  points: number;
  /** Passives to take before the socket. */
  path: string[];
  replaces: string | null;
  /** The copied jewel is the one in this socket. */
  already_socketed?: boolean;
  dps_pct: number | null;
  ehp_pct: number | null;
  /** What the path gives without the jewel. */
  path_dps_pct?: number | null;
  path_ehp_pct?: number | null;
  /** The best single other passive for the same points; only searched for cheap sockets. */
  elsewhere?: Partial<Record<"dps" | "ehp", { name: string; points: number; pct: number | null }>>;
}

export interface OverlayComparisonResult {
  weapon_pending?: boolean;
  pob_pending?: boolean;
  goal_fit?: { name: string; total: number; matched: number; partial: number; ignored: number; percent: number | null; missing: string[] };
  sale?: ItemSale;
  /** Jewels only: every socket the jewel can go into. */
  jewel_sockets?: OverlayJewelSocket[];
  item_value?: OverlayItemValue;
  verdict: "upgrade" | "sidegrade" | "downgrade" | "inspect";
  /** Set once this item was equipped into the session build. */
  applied?: OverlayLocalChange;
  /** The session whose build this was compared against. */
  session_id?: string | null;
  /** PoB2 character DPS is still being worked out (non-English item being translated by the AI CLI). */
  character_pending?: boolean;
  /** Longest the background translation can take before the server gives up, in seconds. */
  character_pending_timeout_s?: number;
  /** Present whenever there is no PoB2 character result and nothing is pending. */
  character_unavailable?: OverlayCharacterUnavailable;
  translation?: OverlayTranslationInfo;
  matched_slot: string | null;
  matched_slot_label: string;
  available_slots: { slot: string; label: string }[];
  candidate: ParsedPoEItem;
  equipped: {
    slot: string;
    name: string;
    rarity: string;
    item_class: string;
    icon_url?: string;
    stats: string[];
    modifiers: string[];
    sockets?: number;
    runes?: string[];
    rune_mods?: string[];
  } | null;
  deltas: {
    dps?: {
      candidate_total: number;
      equipped_total: number;
      diff: number;
      pct: number;
      pdps_diff: number;
      edps_diff: number;
      cdps_diff: number;
    };
    defences?: Record<string, number>;
    resistances?: Record<string, number>;
    highlights?: Record<string, number>;
    character?: OverlayCharacterImpact;
  };
  resistance_impact: ResistanceImpact[];
  warnings: string[];
  summary: string;
}

export interface OverlayBuildSummary {
  weapon_set?: number;
  synced_at?: number;
  local_saved_at?: number;
  title: string;
  url: string;
  class_name: string;
  ascendancy: string;
  level?: number | null;
  pob_stats?: PoBCalculatedStats;
  pob_config?: PoBConfigSummary;
  guide_notes?: string;
  items: MobalyticsItem[];
  /** Weapons of weapon sets 2 and 3 */
  swap_items?: MobalyticsItem[];
  skills: MobalyticsSkill[];
  keystones: { id?: string; name: string; stats: string[] }[];
  notables: { id?: string; name: string; stats: string[] }[];
  /** Items equipped from the overlay since the last PoB2 import; Refresh PoB2 replaces them. */
  local_changes?: OverlayLocalChange[];
}

export interface OverlayStateResponse {
  sessions: SessionSummary[];
  active_session: {
    id: string;
    title: string;
    env_key: string;
    env_title: string;
    character_memory: CharacterMemory;
  } | null;
  build: OverlayBuildSummary | null;
  client_log: ClientLogState;
  preferences: OverlayPreferences;
  latest_comparison: OverlayComparisonResult | null;
  latest_comparison_raw: string;
  latest_comparison_at: number;
  /** The native overlay window is open (it applies its own settings). */
  overlay_running: boolean;
  game_startup?: { available: boolean; enabled: boolean };
  drawer_key: string;
}

export async function getOverlayState(
  sessionId?: string | null
): Promise<OverlayStateResponse> {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
  const res = await fetch(`${API_BASE}/api/overlay/state${qs}`);
  if (!res.ok) throw new Error(`Failed to fetch overlay state (${res.status})`);
  return res.json();
}

export async function compareOverlayItem(
  rawText: string,
  options?: {
    sessionId?: string | null;
    slotOverride?: string | null;
    source?: "manual" | "clipboard" | "hotkey" | "appraise";
    /** Judge the item alone; without it the server falls back to the newest build. */
    withoutBuild?: boolean;
  }
): Promise<{ session_id: string | null; comparison: OverlayComparisonResult }> {
  const res = await fetch(`${API_BASE}/api/overlay/compare-item`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      raw_text: rawText,
      session_id: options?.sessionId || null,
      slot_override: options?.slotOverride || null,
      source: options?.source || "manual",
      without_build: options?.withoutBuild || false,
    }),
  });
  if (!res.ok) {
    let detail = `Item compare failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = err.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

export async function checkItemPrice(rawText: string): Promise<ItemPriceResult> {
  const res = await fetch(`${API_BASE}/api/overlay/item-price`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ raw_text: rawText }),
  });
  if (!res.ok) throw new Error(`Price check failed (${res.status})`);
  return res.json();
}

export interface OverlayLocalChangeResponse {
  ok: boolean;
  session_id: string;
  message: string;
  local_changes: OverlayLocalChange[];
  /** The comparison on screen recomputed against the changed build (null when there is none). */
  comparison: OverlayComparisonResult | null;
  loaded_build: MobalyticsBuild;
}

async function postLocalChange(
  path: string,
  body: Record<string, unknown>,
  fallback: string
): Promise<OverlayLocalChangeResponse> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${fallback} (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err?.detail === "string") detail = err.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

/** The player equipped this item in game: put it into the session build as a local change. */
export async function equipOverlayItem(
  sessionId: string,
  rawText: string,
  slot: string
): Promise<OverlayLocalChangeResponse> {
  return postLocalChange(
    "/api/overlay/equip-item",
    { session_id: sessionId, raw_text: rawText, slot },
    "Could not equip the item"
  );
}

/** Discard every local change of the session and restore the build as imported from PoB2. */
export async function undoOverlayLocalChanges(
  sessionId: string
): Promise<OverlayLocalChangeResponse> {
  return postLocalChange(
    "/api/overlay/undo-local-changes",
    { session_id: sessionId },
    "Could not undo the local changes"
  );
}

export async function clearOverlayComparison(): Promise<void> {
  await fetch(`${API_BASE}/api/overlay/clear-comparison`, { method: "POST" });
}

export async function setOverlayGameStartup(enabled: boolean): Promise<{ available: boolean; enabled: boolean }> {
  const res = await fetch(`${API_BASE}/api/overlay/game-startup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  if (!res.ok) throw new Error("Could not change overlay startup");
  return res.json();
}

export async function updateOverlayConfig(patch: {
  comparison_session_id?: string;
  client_txt_path?: string;
  auto_compare_clipboard?: boolean;
  auto_hide_outside_poe2?: boolean;
  show_mini_hud?: boolean;
  opacity?: number;
  click_through?: boolean;
}): Promise<{ preferences: OverlayPreferences; client_log: ClientLogState }> {
  const res = await fetch(`${API_BASE}/api/overlay/config`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  if (!res.ok) {
    let detail = `Failed to update overlay config (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err?.detail === "string") detail = err.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

/** Ask the running overlay window to do something (see OverlayHUD.applyOverlayCommand). */
export async function sendOverlayCommand(
  command: "set_drawer_key" | "reset_drawer_key" | "quit",
  payload?: Record<string, unknown>
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/overlay/command`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ command, payload: payload ?? null }),
  });
  if (!res.ok) throw new Error(`Could not reach the overlay (${res.status})`);
}

/** A compared item as a chat attachment. */
export function comparisonElement(comparison: OverlayComparisonResult): AttachedBuildElement {
  return {
    kind: "item",
    name: comparison.candidate.name || comparison.candidate.base_type || "Candidate Item",
    subtitle: `${comparison.matched_slot_label} (${comparison.verdict.toUpperCase()})`,
    data: {
      source: "overlay_compare",
      verdict: comparison.verdict,
      candidate: comparison.candidate,
      equipped: comparison.equipped,
      deltas: comparison.deltas,
      resistance_impact: comparison.resistance_impact,
      warnings: comparison.warnings,
      summary: comparison.summary,
    },
  };
}

/** The question and attachment behind "Ask AI: should I equip this?" (overlay and main app). */
export function askAboutComparison(comparison: OverlayComparisonResult): {
  prompt: string;
  element: AttachedBuildElement;
} {
  const name = comparison.candidate.name || comparison.candidate.base_type || comparison.matched_slot_label;
  return {
    // In the UI language, as the answer follows the question's. The numbers are in the attachment.
    prompt: translate("chat.q_swap", { name, slot: serverText(comparison.matched_slot_label) }),
    element: comparisonElement(comparison),
  };
}

export function getOverlayEventsUrl(): string {
  return `${API_BASE}/api/overlay/events`;
}

export async function launchInGameOverlay(): Promise<{
  launched: boolean;
  already_running: boolean;
  message: string;
}> {
  const res = await fetch(`${API_BASE}/api/overlay/launch`, {
    method: "POST",
  });
  if (!res.ok) {
    let detail = `Failed to launch overlay (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = err.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

export interface ItemRatingMod {
  type: "Prefix" | "Suffix" | null;
  affix: string;
  lines: string[];
  tier: number | null;
  tiers: number | null;
  best_tier: number | null;
  /** False when this mod changes none of the DPS, defence and resistance stats PoB2 reports. */
  used?: boolean;
}

export interface ItemRating {
  slot: string;
  name: string;
  rarity: string;
  rating: string | null;
  reasons: string[];
  mods: ItemRatingMod[];
  impact: { label: string; text: string }[] | null;
}

export interface ItemUpgrade {
  slot: string;
  pob_slot: string;
  current: string;
  gain: number;
  mods: { type: "Prefix" | "Suffix"; lines: string[]; gain: number }[];
  compare: { label: string; now: number; target: number }[];
  advice: { action: "now" | "wait"; level: number; text: string };
  /** Items with most of the mods above */
  trade_url: string | null;
  /** Ranked by PoB2's weights for this build; the trade site wants a login for it */
  weighted_trade_url?: string | null;
}

async function postItemCheck(path: string, body: object) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `Could not check the items (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err?.detail === "string") detail = err.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

export async function rateEquippedItems(sessionId: string): Promise<ItemRating[]> {
  return (await postItemCheck("/api/item-ratings", { session_id: sessionId })).items;
}

/** The ratings already made for the session's current build, or null when it has not been rated. */
export async function getSavedItemRatings(sessionId: string): Promise<ItemRating[] | null> {
  const res = await fetch(`${API_BASE}/api/item-ratings?session_id=${encodeURIComponent(sessionId)}`);
  return res.ok ? (await res.json()).items ?? null : null;
}

/** Click handler that opens trade site links in the default browser, also when the app runs in another one. */
export async function openTradeLink(e: { preventDefault: () => void }, url: string | undefined) {
  if (!url?.startsWith("https://www.pathofexile.com/trade2/")) return;
  e.preventDefault();
  try {
    const res = await fetch(`${API_BASE}/api/open-trade-link`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    if (res.ok && (await res.json()).opened) return;
  } catch {
    // Opened here instead
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

async function postSignIn<T>(step: "start" | "finish", body?: object): Promise<T> {
  const res = await fetch(`${API_BASE}/api/sign-in/${step}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail || `API error (${res.status})`);
  return res.json();
}

/** Opens Google's sign-in page in the default browser; the link is for when that did not work. */
export function startSignIn(): Promise<{ url: string; opened: boolean }> {
  return postSignIn("start");
}

/** False when the code was refused: only a new start gives a usable page. */
export async function finishSignIn(code: string): Promise<boolean> {
  return (await postSignIn<{ signed_in: boolean }>("finish", { code })).signed_in;
}

/** The most helpful mods for one slot, or null when nothing is clearly better. */
export async function findItemUpgrade(sessionId: string, slot: string): Promise<ItemUpgrade | null> {
  return (await postItemCheck("/api/item-upgrade", { session_id: sessionId, slot })).upgrade;
}

export type RespecGoal = "no_loss" | "dps" | "ehp";
export type RespecMode = "next" | "respec";

export interface PassivePlanNode {
  id: string;
  name: string;
  type: string;
  /** 0: shared by all weapon sets */
  weapon_set: number;
  /** 1, 2, 3...: the order to do it in the game */
  step: number;
  stats: string[];
  attribute?: string;
  /** PoB2 shows no change without it */
  no_effect?: boolean;
  /** Its stat lines that PoB2 cannot calculate */
  not_calculated?: string[];
}

/** Passives to refund and to take, calculated by PoB2. */
export interface PassivePlan {
  ok: true;
  goal: RespecGoal;
  mode: RespecMode;
  points: number;
  active_weapon_set: number;
  build_id: string;
  dps_stat: string;
  main_skill: string | null;
  remove: PassivePlanNode[];
  add: PassivePlanNode[];
  points_left: number;
  before: { dps: number; ehp: number };
  after: { dps: number; ehp: number };
  dps_pct: number;
  ehp_pct: number;
  /** Every other stat that changes, what gets worse first */
  changes: { label: string; before: number; after: number; percent: boolean; better: boolean }[];
  other_sets: { weapon_set: number; before: { dps: number; ehp: number }; after: { dps: number; ehp: number } }[];
  kept_not_calculated: string[];
  /** Worth more in play than PoB2 shows: their condition is off in its Config. Missing in plans saved before. */
  kept_condition_off?: {
    name: string;
    stats: string[];
    /** The reason when it is not a condition: the Config holds less Rage than the build's maximum */
    rage_below_maximum?: { now: number; maximum: number };
  }[];
  search_complete: boolean;
}

export type PassiveRespecResult = PassivePlan | { ok: false; error: string; message: string };

export interface PassiveRespecOptions {
  skill_key?: string | null;
  goal: RespecGoal;
  mode: RespecMode;
  points: number;
  /** 0: shared passives only, 1-3: that set only, null: what the mode allows */
  weapon_set: number | null;
}

export type RespecSkill = { key: string; index: number; name: string; main: boolean };

export async function passiveSkills(sessionId: string): Promise<RespecSkill[]> {
  return (await postItemCheck("/api/passive-respec/skills", { session_id: sessionId })).skills;
}

export async function findPassivePlan(sessionId: string, options: PassiveRespecOptions): Promise<PassiveRespecResult> {
  return postItemCheck("/api/passive-respec", { session_id: sessionId, ...options });
}

/** What a build guide file asks for in one slot, checked against the equipped item. */
export interface GuideSlot {
  unique: string;
  wearing_unique: boolean;
  base: string;
  /** Set when the guide's advice for this slot starts at a higher level than the character has. */
  from_level: number | null;
  wants: { text: string; have: "yes" | "partly" | "no" | "unknown" }[];
  notes: string[];
}

export interface GuideSkill {
  name: string;
  have: "yes" | "no";
  from_level: number | null;
  /** "partly": another tier of the same support gem is linked */
  supports: { name: string; have: "yes" | "partly" | "no" }[];
}

export interface BuildGuide {
  name: string;
  stages: string[];
  stage: number;
  description: string;
  slots: Record<string, GuideSlot>;
  skills: GuideSkill[];
  passives?: {total: number; missing: string[]; missing_names: string[]; unresolved: number};
}

async function guideRequest(query: string, init?: RequestInit): Promise<BuildGuide | null> {
  const res = await fetch(`${API_BASE}/api/build-guide${query}`, init);
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `Could not read the guide (${res.status})`);
  }
  return body?.guide ?? null;
}

function postGuide(path: string, body: object) {
  return guideRequest(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getBuildGuide(sessionId: string, variant: number) {
  return guideRequest(`?session_id=${encodeURIComponent(sessionId)}&variant=${variant}`);
}

/** Add the game's Build Planner file (.build), or the .zip Mobalytics exports, as this build's guide. */
export async function uploadBuildGuide(sessionId: string, file: File) {
  if (file.size > 5_000_000) throw new Error("The file is too large (max 5 MB).");
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("The file could not be read."));
    reader.readAsDataURL(file);
  });
  return postGuide("", {
    session_id: sessionId,
    filename: file.name,
    content_base64: dataUrl.slice(dataUrl.indexOf(",") + 1),
  });
}

export function uploadPoBGuide(sessionId: string, code: string) {
  return postGuide("/pob", { session_id: sessionId, code_or_url: code.trim() });
}

export function setBuildGuideStage(sessionId: string, stage: number) {
  return postGuide("/stage", { session_id: sessionId, stage });
}

export function deleteBuildGuide(sessionId: string) {
  return guideRequest(`?session_id=${encodeURIComponent(sessionId)}`, { method: "DELETE" });
}

export interface SquireSkill {
  name: string;
  kind: "skill" | "support";
  level: number;
  quality: number;
}

export interface SquireState {
  items: MobalyticsItem[];
  skills: SquireSkill[];
  has_overrides: boolean;
  available: boolean;
}

export async function getSquireGear(sessionId: string): Promise<SquireState> {
  const res = await fetch(`${API_BASE}/api/squire?session_id=${encodeURIComponent(sessionId)}`);
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `Could not load Squire gear (${res.status})`);
  }
  return body;
}

export async function setSquireItem(
  sessionId: string,
  rawText: string,
  slot?: string
): Promise<SquireState & { slot: string; item: MobalyticsItem }> {
  const res = await fetch(`${API_BASE}/api/squire/item`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, raw_text: rawText, slot: slot || undefined }),
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `Could not equip Squire item (${res.status})`);
  }
  return body;
}

export async function setSquireSkills(sessionId: string, skills: SquireSkill[]): Promise<SquireState> {
  const res = await fetch(`${API_BASE}/api/squire/skills`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, skills }),
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `Could not update Squire skills (${res.status})`);
  }
  return body;
}

export async function resetSquireGear(sessionId: string): Promise<SquireState> {
  const res = await fetch(`${API_BASE}/api/squire/reset`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `Could not reset Squire gear (${res.status})`);
  }
  return body;
}

export async function deleteSquireItem(sessionId: string, slot?: string): Promise<SquireState> {
  const qs = slot
    ? `?session_id=${encodeURIComponent(sessionId)}&slot=${encodeURIComponent(slot)}`
    : `?session_id=${encodeURIComponent(sessionId)}`;
  const res = await fetch(`${API_BASE}/api/squire/item${qs}`, { method: "DELETE" });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `Could not remove Squire item (${res.status})`);
  }
  return body;
}
