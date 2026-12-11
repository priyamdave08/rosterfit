import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { get } from "../lib/api";
import { fixed, height, pct } from "../lib/format";
import { useTeam } from "../lib/team";
import { useUrlParam } from "../lib/url";
import type { Bio, Person, PlayerCard, Season } from "../lib/types";
import { Radar, ZoneChart } from "../components/Charts";
import { PageHeader, Section, Segmented, TextField } from "../components/Controls";
import { DataTable, type Column } from "../components/DataTable";
import { StatLine } from "../components/StatLine";
import { Empty, ErrorState, Skeleton } from "../components/States";
import { Twill } from "../components/Twill";
import { Headshot } from "../components/Headshot";
import { ContractPanel } from "../components/Money";
import s from "./Page.module.css";

const season = (y: number) => `${y - 1}-${String(y).slice(-2)}`;
const SOURCE_HELP: Record<string, string> = {
  nba: "Regularised NBA stats",
  "nba+college": "Young player: NBA stats blended with his college projection",
  college: "Rookie with no NBA minutes: college projection",
};

const ordinal = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th"}`;

/** "G, 6'5, 205 lb, age 28, 8th season" from whatever ESPN lists for him. ESPN counts the current season, rookies as 0. */
function bioLine(b: Bio): string {
  const parts = [
    b.position,
    b.height_in != null ? height(b.height_in) : null,
    b.weight_lb != null ? `${b.weight_lb.toFixed(0)} lb` : null,
    b.age != null ? `age ${Math.floor(b.age)}` : null,
    b.experience != null ? (b.experience === 0 ? "rookie" : `${ordinal(b.experience)} season`) : null,
  ];
  return parts.filter(Boolean).join(", ");
}

type View = "advanced" | "per100" | "shooting";
const VIEWS: { value: View; label: string }[] = [
  { value: "advanced", label: "Advanced" },
  { value: "per100", label: "Per 100 possessions" },
  { value: "shooting", label: "Shooting" },
];
const BASE: Column<Season>[] = [
  { key: "s", header: "Season", align: "left", sortValue: (x) => x.season, render: (x) => season(x.season) },
  { key: "t", header: "Team", align: "left", render: (x) => x.team_id },
  { key: "g", header: "G", sortValue: (x) => x.g, render: (x) => fixed(x.g, 0) },
  { key: "mp", header: "MP", sortValue: (x) => x.mp, render: (x) => fixed(x.mp, 0) },
];
const num = (key: string, header: string, get: (x: Season) => number | null | undefined, dp = 1, help?: string): Column<Season> => ({
  key,
  header,
  help,
  sortValue: (x) => get(x) ?? -Infinity,
  render: (x) => fixed(get(x), dp),
});
const share = (key: string, header: string, get: (x: Season) => number | null | undefined, help?: string): Column<Season> => ({
  key,
  header,
  help,
  sortValue: (x) => get(x) ?? -Infinity,
  render: (x) => pct(get(x), 1),
});
const COLUMNS: Record<View, Column<Season>[]> = {
  advanced: [
    ...BASE,
    num("age", "Age", (x) => x.age, 0),
    num("per", "PER", (x) => x.per),
    share("ts", "TS%", (x) => x.ts_pct),
    num("usg", "USG%", (x) => x.usg_pct),
    num("bpm", "BPM", (x) => x.bpm),
    num("obpm", "OBPM", (x) => x.obpm),
    num("dbpm", "DBPM", (x) => x.dbpm),
    num("vorp", "VORP", (x) => x.vorp),
    num("ws", "WS", (x) => x.ws, 1, "Win shares: offensive plus defensive"),
    num("ws48", "WS/48", (x) => x.ws_per_48, 3),
    num("o", "ORtg", (x) => x.off_rtg, 0, "Points produced per 100 possessions"),
    num("d", "DRtg", (x) => x.def_rtg, 0, "Points allowed per 100 possessions"),
    num("ast", "AST%", (x) => x.ast_pct, 1, "Share of teammate field goals he assisted while on the floor"),
    num("tov", "TOV%", (x) => x.tov_pct, 1, "Turnovers per 100 plays"),
    num("trb", "TRB%", (x) => x.trb_pct, 1, "Share of available rebounds he grabbed"),
    num("stl", "STL%", (x) => x.stl_pct, 1),
    num("blk", "BLK%", (x) => x.blk_pct, 1),
  ],
  per100: [
    ...BASE,
    num("pts", "PTS", (x) => x.pts_per_poss),
    num("trb", "REB", (x) => x.trb_per_poss),
    num("ast", "AST", (x) => x.ast_per_poss),
    num("stl", "STL", (x) => x.stl_per_poss),
    num("blk", "BLK", (x) => x.blk_per_poss),
    num("tov", "TOV", (x) => x.tov_per_poss),
    num("fga", "FGA", (x) => x.fga_per_poss),
    num("fg3a", "3PA", (x) => x.fg3a_per_poss),
    num("fta", "FTA", (x) => x.fta_per_poss),
  ],
  shooting: [
    ...BASE,
    share("efg", "eFG%", (x) => x.efg_pct, "Field goal percentage with threes counted at 1.5"),
    share("fg2", "2P%", (x) => x.fg2_pct),
    share("fg3", "3P%", (x) => x.fg3_pct),
    share("ft", "FT%", (x) => x.ft_pct),
    share("3par", "3PA rate", (x) => x.fg3a_per_fga_pct, "Share of his shots taken from three"),
    share("ftr", "FT rate", (x) => x.fta_per_fga_pct, "Free throw attempts per field goal attempt"),
    num("dist", "Avg. dist.", (x) => x.avg_dist, 1, "Average shot distance in feet"),
    share("rim", "At rim", (x) => x.pct_fga_00_03, "Share of shots from 0 to 3 feet"),
    share("rimfg", "Rim FG%", (x) => x.fg_pct_00_03),
    share("mid", "Long mid", (x) => x.pct_fga_16_xx, "Share of shots from 16 feet out to the arc"),
    share("c3", "Corner 3s", (x) => x.pct_fg3a_corner3, "Share of his threes taken from the corners"),
    share("c3fg", "Corner 3P%", (x) => x.fg_pct_corner3),
    share("dunk", "Dunks", (x) => x.pct_fga_dunk, "Share of shots that were dunks"),
    share("a3", "Assisted 3s", (x) => x.pct_ast_fg3, "Share of made threes that were assisted"),
  ],
};

export function PlayerCards() {
  const { meta } = useTeam();
  // Search text and the open card live in the URL (?q=wemb&player=ID) so a card can be linked.
  const [qParam, setQParam] = useUrlParam("q");
  const [q, setQLocal] = useState(qParam ?? "");
  const setQ = (v: string) => {
    setQLocal(v);
    setQParam(v.trim() || null);
  };
  const [dq, setDq] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDq(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  const search = useQuery({ queryKey: ["players", dq], queryFn: () => get<{ count: number; players: Person[] }>("/ui/players", { q: dq, limit: 60 }), placeholderData: (prev) => prev });
  const [pid, setPid] = useUrlParam("player");
  const list = search.data?.players ?? [];
  const current = pid && list.some((p) => p.id === pid) ? pid : list[0]?.id ?? null;

  return (
    <>
      <PageHeader title="Player Cards" />
      <div className={s.cardsLayout}>
        <aside className={s.searchCol}>
          <TextField label="Search players" value={q} onChange={setQ} placeholder="Name or team code, e.g. wemb, Doncic, SAS…" type="search" name="player-search" spellCheck={false} help="Matches any part of a name, ignores accents and tolerates typos. A team code lists that roster." />
          {search.error ? (
            <ErrorState error={search.error} onRetry={() => search.refetch()} />
          ) : !search.data ? (
            <Skeleton height={300} label="Searching players" />
          ) : list.length === 0 ? (
            <Empty>No players match “{dq}”. Try part of a first or last name, or a team code such as BOS.</Empty>
          ) : (
            <>
              <p className={s.hint} aria-live="polite">
                {dq ? `${search.data.count} match${search.data.count === 1 ? "" : "es"}` : "Players by minutes"}
                {search.data.count > list.length ? `, showing ${list.length}` : ""}
              </p>
              <ul className={`${s.resultList} scroll-area`} data-lenis-prevent aria-label="Players">
                {list.map((p) => (
                  <li key={p.id}>
                    <button type="button" className={`${s.result} ${p.id === current ? s.resultOn : ""}`} aria-pressed={p.id === current} onClick={() => setPid(p.id)}>
                      <Headshot person={p} />
                      <span>{p.name}</span>
                      <span className={s.resultTeam}>{p.team}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </aside>
        <div>{current ? <Card key={current} id={current} labels={meta?.nba_label_pos} /> : null}</div>
      </div>
    </>
  );
}

function Card({ id, labels }: { id: string; labels?: Record<string, [number, number]> }) {
  const card = useQuery({ queryKey: ["card", id], queryFn: () => get<PlayerCard>(`/ui/players/${encodeURIComponent(id)}`) });
  const seasons = card.data?.seasons ?? [];
  const [sea, setSea] = useState<number | null>(null);
  const [view, setView] = useState<View>("advanced");
  const chosen = sea ?? seasons[0]?.season ?? null;
  if (card.error) return <ErrorState error={card.error} onRetry={() => card.refetch()} />;
  if (!card.data) return <Skeleton height={600} label="Loading player card" />;
  const c = card.data;
  return (
    <div style={{ display: "grid", gap: "var(--s-5)" }}>
      <div className={s.cardHead}>
        <Headshot person={c} size="lg" />
        <div className={s.cardIdent}>
          <h2>{c.name}</h2>
          <p className={s.cardTeam}>
            {c.jersey && <Twill person={c} />}
            <span>{c.team === "FA" ? "Free agent" : c.team}</span>
          </p>
          {bioLine(c.bio) && <p className={s.hint}>{bioLine(c.bio)}</p>}
        </div>
      </div>
      <StatLine
        stats={[
          { label: "Archetype", value: c.archetype ?? "n/a" },
          { label: "BPM (regularised)", value: c.bpm, signed: true, help: "Box plus/minus, shrunk toward his position's average when minutes are limited" },
          { label: "True shooting", value: c.ts_pct * 100, decimals: 1, suffix: "%" },
          { label: "Usage", value: c.usg_pct, decimals: 1, suffix: "%", help: "Share of team plays he finishes with a shot, free throws or a turnover while on the floor" },
          ...(seasons[0]
            ? [
                { label: `VORP, ${season(seasons[0].season)}`, value: seasons[0].vorp, decimals: 1, help: "Value over a replacement-level player, in points per 100 team possessions over the season" },
                { label: `Win shares, ${season(seasons[0].season)}`, value: seasons[0].ws, decimals: 1 },
              ]
            : []),
          { label: "Profile source", value: c.source, help: SOURCE_HELP[c.source] },
        ]}
      />
      <div className={s.pair} style={{ marginTop: 0 }}>
        <div style={{ display: "grid", gap: "var(--s-3)" }}>
          {seasons.length && chosen != null && labels ? (
            <>
              <label className={s.selectField}>
                <span>Season</span>
                <select value={chosen} onChange={(e) => setSea(Number(e.target.value))}>
                  {seasons.map((x) => (
                    <option key={x.season} value={x.season}>
                      {season(x.season)}
                    </option>
                  ))}
                </select>
              </label>
              <ZoneChart title={`Shot zones, ${season(chosen)}`} scheme="nba" zones={c.zones[String(chosen)]} labels={labels} />
            </>
          ) : (
            <Empty>No NBA shooting data yet. This player's profile is a projection from college stats.</Empty>
          )}
        </div>
        <Radar title="League percentiles (500+ min)" items={c.percentiles.map((p) => ({ label: p.label, pct: p.pct }))} />
      </div>
      {c.contract && (
        <Section title="Contract" description="Salary by season against what his projected production is worth at today's market price.">
          <ContractPanel c={c.contract} />
        </Section>
      )}
      {seasons.length > 0 && (
        <Section title="Season by season" description="Traded seasons show his combined line across teams. Source: Basketball-Reference.">
          <Segmented<View> label="Stats" options={VIEWS} value={view} onChange={setView} />
          <DataTable caption={`Season by season, ${VIEWS.find((v) => v.value === view)!.label.toLowerCase()}`} rowKey={(x) => String(x.season)} rows={seasons} columns={COLUMNS[view]} />
        </Section>
      )}
    </div>
  );
}
