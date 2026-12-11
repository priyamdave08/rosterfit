// Response shapes of the RosterFit /ui API (src/rosterfit/api/ui.py). Values are engine
// outputs, already JSON-cleaned server side; the front end only formats them.

export interface Team {
  abbr: string;
  name: string;
  color: string;
  alt_color: string;
}

export interface Meta {
  season: string;
  warehouse_built: string | null;
  teams: Team[];
  labels: { stats: Record<string, string>; college: Record<string, string>; profile: Record<string, string> };
  shooter_help: string;
  memo_writer: "bedrock" | "anthropic" | "none" | string;
  spots: Record<string, [number, number, string]>;
  nba_label_pos: Record<string, [number, number]>;
  college_label_pos: Record<string, [number, number]>;
}

export interface Person {
  id: string;
  name: string;
  short: string;
  jersey: string | null;
  team: string;
  label: string;
  kind: "nba" | "prospect";
  /** ESPN headshot link, or null when ESPN has no photo of him. */
  headshot: string | null;
}

export interface LineupRow {
  rank: number;
  ids: string[];
  players: Person[];
  net: number;
  off: number;
  def: number;
  shooters: number;
  spacing: number;
  usage_total: number;
}

export interface LineupList {
  count: number;
  lineups: LineupRow[];
}

export interface LineupMetrics {
  net: number;
  off: number;
  def: number;
  shooters: number;
  creators: number;
  rim_protectors: number;
  spacing: number;
  usage_total: number;
}

export interface SpotPlayer {
  player: string;
  id: string | null;
  spot: string;
  x: number;
  y: number;
  kind: "corner" | "wing" | "top" | "dunker" | "elbow";
  radius: number;
}

export interface Driver {
  feature: string;
  label: string;
  value: number;
  net_impact?: number;
  impact_vorp?: number;
}

export interface LineupDetail {
  players: Person[];
  metrics: LineupMetrics;
  realistic: boolean;
  highlight: string | null;
  spacing: { players: SpotPlayer[]; perimeter_threats: number; paint_bodies: number; congested: boolean };
  drivers: Driver[];
  shot_diet: { zone: string; share: number }[];
}

export interface CustomLineup extends LineupDetail {
  rank: number;
  of: number;
  outside: string[];
  best: LineupMetrics;
}

export interface RosterPlayer extends Person {
  source: string;
  archetype: string | null;
  mp: number | null;
  bpm: number;
  obpm: number;
  dbpm: number;
  ts_pct: number;
  usg_pct: number;
  fg3_pct_eb: number;
  fg3a_per_poss: number;
  ast_pct: number;
  blk_pct: number;
}

export interface Prospect {
  torvik_id: number;
  player: string;
  team: string;
  class_yr: string;
  age_at_draft: number | null;
  height_in: number | null;
  bpm: number;
  grade: string;
  grade_score: number;
  expected_vorp_4yr: number;
  hit_prob: number;
  bust_prob: number;
  likeliest_path: string;
  archetype: string | null;
  total_min: number;
  draft_prob: number;
  headshot: string | null;
}

export interface Board {
  count: number;
  prospects: Prospect[];
}

export interface Zone {
  freq: number;
  fg: number;
  lg_fg: number;
}

export interface Comp {
  nba_name: string;
  team: string;
  draft_year: number;
  pick: number | null;
  outcome: string;
  vorp_4yr: number;
  mp_4yr: number;
  similarity: number;
}

/** One college season, as Bart Torvik reports it. Shooting pcts (fg3_pct...) are 0 to 1; rate
 * stats (efg, ts, usg, ast_pct...) are 0 to 100. */
export interface CollegeSeason {
  season: number;
  team: string;
  conf: string | null;
  class_yr: string | null;
  gp: number;
  mpg: number;
  pts_pg: number;
  reb_pg: number;
  oreb_pg: number;
  dreb_pg: number;
  ast_pg: number;
  stl_pg: number;
  blk_pg: number;
  ortg: number;
  adj_drtg: number;
  usg: number;
  efg: number;
  ts: number;
  ast_pct: number;
  tov_pct: number;
  orb_pct: number;
  drb_pct: number;
  stl_pct: number;
  blk_pct: number;
  ftr: number;
  ast_tov: number;
  porpag: number;
  dporpag: number;
  obpm: number;
  dbpm: number;
  rim_m: number;
  rim_a: number;
  rim_pct: number | null;
  mid_m: number;
  mid_a: number;
  mid_pct: number | null;
  fg2m: number;
  fg2a: number;
  fg2_pct: number | null;
  fg3m: number;
  fg3a: number;
  fg3_pct: number | null;
  ftm: number;
  fta: number;
  ft_pct: number | null;
  dunk_m: number;
  dunk_a: number;
}

export interface ProspectReport {
  torvik_id: number;
  profile: Prospect;
  headshot: string | null;
  college: CollegeSeason[];
  tiers: { path: string; prob: number }[];
  drivers: Driver[];
  zones: Record<string, Zone>;
  comps: Comp[];
}

export interface Memo {
  text: string;
  provider: string;
  model: string | null;
}

export interface FitRow {
  player_id: string;
  player: string;
  grade: string;
  grade_score: number;
  fit_score: number;
  board_score: number;
  gain_vs_current_best: number;
  synergy: number;
  displaces: string;
  bust_prob: number;
  hit_prob: number;
  headshot: string | null;
}

export interface DraftFit {
  team: string;
  talent_weight: number;
  rows: FitRow[];
  best_with_top: LineupDetail | null;
}

/** A person in a move picker, with this season's cap figure when he holds a contract. */
export type PoolPerson = Person & { salary?: number | null };

export interface MovePool {
  mode: "signing" | "trade";
  count: number;
  players: PoolPerson[];
  roster: PoolPerson[];
  books: TeamSheet | null;
}

// ---------------------------------------------------------------- money (contracts and the cap)
export interface CapLevel {
  label: string;
  value: number;
}

/** League figures sent with every money number. */
export interface Market {
  /** Dollars teams pay today per projected win above replacement. */
  per_win: number;
  minimum: number;
  cap_growth: number;
  levels: CapLevel[];
}

export interface TeamSheet extends Market {
  payroll: number;
  dead: number;
  roster: number;
  tier: string;
  tax: number;
  /** Distance to each level: positive = below it. */
  room: Record<string, number>;
}

export interface CapCheck {
  rule: string;
  ok: boolean;
  detail: string;
}

export interface TradeSide {
  team: string;
  team_name: string;
  payroll_before: number;
  payroll_after: number;
  tier_before: string;
  tier_after: string;
  tax_before: number;
  tax_after: number;
  outgoing: number;
  incoming: number;
  roster_after: number;
  legal: boolean;
  checks: CapCheck[];
}

export interface ContractSeason {
  season: number;
  salary: number;
  option: "player" | "team" | null;
  wins: number;
  value: number;
  surplus: number;
}

export interface MoneyRow {
  id: string;
  contract: "active" | "two_way" | "none";
  salary: number;
  wins_now: number;
  years: number | null;
  value_now: number | null;
  salary_left: number | null;
  value_left: number | null;
  /** Value minus salary over the rest of the contract, options used by whoever holds them. */
  surplus: number | null;
  restricted_until: string | null;
  seasons: ContractSeason[];
}

export interface TradeMoney extends Market {
  kind: "trade";
  sides: TradeSide[];
  legal: boolean;
  incoming: (Person & MoneyRow)[];
  outgoing: (Person & MoneyRow)[];
  surplus_in: number;
  surplus_out: number;
  surplus_change: number;
  wins_change: number;
  notes: string[];
}

export interface SigningPath {
  path: string;
  limit: number | null;
  fits: boolean;
  detail: string;
}

export interface SigningMoney extends Market {
  kind: "signing";
  payroll_before: number;
  payroll_after: number;
  tier_before: string;
  tier_after: string;
  tax_before: number;
  tax_after: number;
  roster_before: number;
  roster_after: number;
  players: (Person & { wins_now: number; fair_salary: number; paths: SigningPath[] })[];
  notes: string[];
}

export type PlayerContract = MoneyRow & Market & { fair_salary?: number };

export interface MoveResult {
  team: string;
  after_best: number;
  ceiling_delta: number;
  after_depth: number;
  depth_delta: number;
  players: (Person & { fit_score: number; best_with: number | null; displaces: string | null; synergy: number | null })[];
  before: LineupRow[];
  after: LineupRow[];
  best_after: LineupDetail;
  money: TradeMoney | SigningMoney | null;
}

/** One NBA season (the multi-team total when he was traded). Percentages of attempts are 0 to 1;
 * rate stats (ast_pct, usg_pct...) are Basketball-Reference's 0 to 100. */
export interface Season {
  season: number;
  team_id: string;
  age: number;
  g: number;
  mp: number;
  per: number;
  ts_pct: number;
  usg_pct: number;
  bpm: number;
  obpm: number;
  dbpm: number;
  vorp: number;
  ws: number;
  ows: number;
  dws: number;
  ws_per_48: number;
  off_rtg: number;
  def_rtg: number;
  ast_pct: number;
  tov_pct: number;
  orb_pct: number;
  drb_pct: number;
  trb_pct: number;
  stl_pct: number;
  blk_pct: number;
  pts_per_poss: number;
  trb_per_poss: number | null;
  ast_per_poss: number;
  stl_per_poss: number | null;
  blk_per_poss: number | null;
  tov_per_poss: number;
  fga_per_poss: number;
  fg3a_per_poss: number;
  fta_per_poss: number;
  efg_pct: number;
  fg2_pct: number | null;
  fg3_pct: number | null;
  ft_pct: number | null;
  fg3a_per_fga_pct: number;
  fta_per_fga_pct: number;
  avg_dist: number | null;
  pct_fga_00_03: number | null;
  fg_pct_00_03: number | null;
  pct_fga_10_16: number | null;
  pct_fga_16_xx: number | null;
  pct_fg3a_corner3: number | null;
  fg_pct_corner3: number | null;
  pct_fga_dunk: number | null;
  pct_ast_fg2: number | null;
  pct_ast_fg3: number | null;
}

export interface Bio {
  position: string | null;
  height_in: number | null;
  weight_lb: number | null;
  age: number | null;
  experience: number | null;
}

export interface PlayerCard extends Person {
  archetype: string | null;
  bpm: number;
  ts_pct: number;
  usg_pct: number;
  source: string;
  bio: Bio;
  contract: PlayerContract | null;
  percentiles: { stat: string; label: string; pct: number }[];
  seasons: Season[];
  zones: Record<string, Record<string, Zone>>;
}

export interface TrajectoryGroup {
  name: string;
  n: number;
  vorp4: number;
  mean_mp_path: number[];
  mean_vorp_path: number[];
}

export interface ValueBacktest {
  seasons: string;
  n: number;
  mae_last_season: number;
  mae_projection: number;
  by_season: { season: number; n: number; last_season: number; projection: number }[];
}

export interface ModelCard {
  lineup_model: Record<string, number>;
  prospect_model: Record<string, number | string[]>;
  trajectory_groups: TrajectoryGroup[];
  value_model: {
    per_win: number;
    minimum: number;
    contracts: number;
    backtest: ValueBacktest | null;
    aging_curve: { age: number; delta: number }[];
  } | null;
}
