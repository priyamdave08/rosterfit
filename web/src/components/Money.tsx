import type { CapCheck, CapLevel, PlayerContract, SigningMoney, TeamSheet, TradeMoney, TradeSide } from "../lib/types";
import { fixed, money, seasonLabel, signed } from "../lib/format";
import { DataTable } from "./DataTable";
import { Headshot } from "./Headshot";
import { StatLine } from "./StatLine";
import { Note } from "./States";
import s from "./Money.module.css";

const SURPLUS_HELP =
  "Projected value minus salary over the rest of the contract. Value = projected wins above replacement x what teams pay per win today, rising with the cap. Player options assume he opts out of a bargain; team options assume the team declines an overpay.";
const WINS_HELP = "Projected wins above replacement this season, from his weighted, age-adjusted box plus/minus and expected minutes.";

const SHORT: Record<string, string> = { "Salary cap": "Cap", "Tax line": "Tax", "First apron": "Apron 1", "Second apron": "Apron 2" };

/** "+$3.1M vs now", or "no change" when the figure does not move. */
const vsNow = (d: number) => (Math.abs(d) < 50_000 ? "no change" : `${money(d, { signed: true })} vs now`);

/** Payroll now and after a move, drawn against the cap, tax line and aprons. */
export function PayrollTrack({ levels, rows }: { levels: CapLevel[]; rows: { label: string; value: number }[] }) {
  const values = [...levels.map((l) => l.value), ...rows.map((r) => r.value)];
  const lo = Math.min(...values) - 15e6;
  const hi = Math.max(...values) + 10e6;
  const at = (v: number) => `${((v - lo) / (hi - lo)) * 100}%`;
  return (
    <figure className={s.track} aria-label={rows.map((r) => `${r.label}: ${money(r.value)}`).join(", ")}>
      <div className={s.rows}>
        {rows.map((r, i) => (
          <div key={r.label} className={s.row}>
            <span className={s.rowLabel}>
              {r.label} <strong>{money(r.value)}</strong>
            </span>
            <span className={s.bar} aria-hidden="true">
              <span className={i === rows.length - 1 ? s.fillNow : s.fillBefore} style={{ width: at(r.value) }} />
            </span>
          </div>
        ))}
        <div className={s.levels} aria-hidden="true">
          {levels.map((l) => (
            <span key={l.label} className={s.level} style={{ left: at(l.value) }} />
          ))}
        </div>
      </div>
      {/* Each rule named where it sits; neighbours alternate rows so close levels never collide. */}
      <div className={s.tags} aria-hidden="true">
        {levels.map((l, i) => (
          <span key={l.label} className={s.tag} style={{ left: at(l.value), top: i % 2 ? "1.2em" : 0 }}>
            {SHORT[l.label] ?? l.label}
          </span>
        ))}
      </div>
      <figcaption className={s.legend}>
        {levels.map((l) => (
          <span key={l.label}>
            {l.label} {money(l.value)}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}

function Checks({ checks }: { checks: CapCheck[] }) {
  return (
    <ul className={s.checks}>
      {checks.map((c, i) => (
        <li key={`${c.rule}-${i}`}>
          <span className={c.ok ? s.pass : s.fail}>{c.ok ? "Pass" : "Fails"}</span>
          <span>
            <strong>{c.rule}.</strong> {c.detail}
          </span>
        </li>
      ))}
    </ul>
  );
}

const tierChange = (a: string, b: string) => (a === b ? `Stays ${b}` : `Moves from ${a} to ${b}`);

function Side({ side, levels }: { side: TradeSide; levels: CapLevel[] }) {
  return (
    <div className={s.side}>
      <h3>
        {side.team_name} <span className={side.legal ? s.pass : s.fail}>{side.legal ? "cap-legal" : "not cap-legal"}</span>
      </h3>
      <p className={s.meta}>
        Sends out {money(side.outgoing)}, takes back {money(side.incoming)}. {tierChange(side.tier_before, side.tier_after)}.
        {side.tax_after > 0 || side.tax_before > 0 ? ` Tax bill ${money(side.tax_before)} to ${money(side.tax_after)}.` : ""}
      </p>
      <PayrollTrack levels={levels} rows={[{ label: "Now", value: side.payroll_before }, { label: "After", value: side.payroll_after }]} />
      <Checks checks={side.checks} />
    </div>
  );
}

type Moving = TradeMoney["incoming"][number] & { dir: "In" | "Out" };

export function TradeMoneyView({ m, teamName }: { m: TradeMoney; teamName: string }) {
  const ours = m.sides[0];
  const rows: Moving[] = [...m.incoming.map((r) => ({ ...r, dir: "In" as const })), ...m.outgoing.map((r) => ({ ...r, dir: "Out" as const }))];
  return (
    <div className={s.stack}>
      <StatLine
        stats={[
          { label: "Cap check", value: m.legal ? "Legal" : "Not legal", help: "Salary matching, aprons, roster size and trade restrictions for every team in the deal" },
          { label: "Payroll after", value: money(ours.payroll_after), delta: vsNow(ours.payroll_after - ours.payroll_before) },
          { label: "Tax bill after", value: money(ours.tax_after), delta: vsNow(ours.tax_after - ours.tax_before), help: "Estimated luxury tax at non-repeater rates" },
          { label: "Contract surplus", value: money(m.surplus_change, { signed: true }), help: `Surplus value coming in minus going out, over the rest of each contract. ${SURPLUS_HELP}` },
          { label: "Wins this season", value: m.wins_change, signed: true, help: `Projected wins above replacement in minus out. ${WINS_HELP}` },
        ]}
      />
      <DataTable
        caption="Contracts in the trade"
        rowKey={(r) => `${r.dir}-${r.id}`}
        rows={rows}
        columns={[
          { key: "d", header: "", align: "left", render: (r) => <span className={s.dir}>{r.dir === "In" ? `To ${teamName}` : "Leaving"}</span> },
          { key: "p", header: "Player", align: "left", render: (r) => <span className={s.who}><Headshot person={r} size="sm" incoming={r.dir === "In"} />{r.name}</span> },
          { key: "s", header: "Salary", sortValue: (r) => r.salary, render: (r) => (r.contract === "two_way" ? "Two-way" : money(r.salary)) },
          { key: "y", header: "Years", sortValue: (r) => r.years ?? 0, render: (r) => r.years ?? "n/a", help: "Seasons left, including this one" },
          { key: "w", header: "Wins this season", sortValue: (r) => r.wins_now, render: (r) => fixed(r.wins_now), help: WINS_HELP },
          { key: "v", header: "Worth this season", sortValue: (r) => r.value_now ?? 0, render: (r) => money(r.value_now) },
          { key: "x", header: "Surplus, rest of deal", sortValue: (r) => r.surplus ?? 0, render: (r) => <span className={(r.surplus ?? 0) >= 0 ? s.pos : s.neg}>{money(r.surplus, { signed: true })}</span>, help: SURPLUS_HELP },
        ]}
      />
      <div className={s.sides}>
        {m.sides.map((side) => (
          <Side key={side.team} side={side} levels={m.levels} />
        ))}
      </div>
      {m.notes.map((n) => (
        <Note key={n}>{n}</Note>
      ))}
      <p className={s.footnote}>
        Teams pay about {money(m.per_win)} per projected win this season. Payroll counts live contracts and dead money from Basketball-Reference; cap holds, incentives and trade
        kickers are left out. Exceptions are assumed unused.
      </p>
    </div>
  );
}

export function SigningMoneyView({ m }: { m: SigningMoney }) {
  return (
    <div className={s.stack}>
      <StatLine
        stats={[
          { label: "Payroll after", value: money(m.payroll_after), delta: vsNow(m.payroll_after - m.payroll_before), help: "If every player signs at his fair salary" },
          { label: "Tax bill after", value: money(m.tax_after), delta: vsNow(m.tax_after - m.tax_before), help: "Estimated luxury tax at non-repeater rates" },
          { label: "Roster after", value: `${m.roster_after} of 15`, help: "Standard contracts; two-way players do not count" },
        ]}
      />
      <DataTable
        caption="What each signing costs"
        rowKey={(r) => r.id}
        rows={m.players}
        columns={[
          { key: "p", header: "Player", align: "left", render: (r) => <span className={s.who}><Headshot person={r} size="sm" incoming />{r.name}</span> },
          { key: "w", header: "Wins this season", sortValue: (r) => r.wins_now, render: (r) => fixed(r.wins_now), help: WINS_HELP },
          { key: "f", header: "Fair salary", sortValue: (r) => r.fair_salary, render: (r) => money(r.fair_salary), help: "His projected wins at what teams pay per win today, between the minimum and 30% of the cap" },
          {
            key: "h",
            header: "How to pay it",
            align: "left",
            render: (r) => {
              if (r.fair_salary <= m.minimum * 1.05) return "Minimum contract";
              const best = r.paths.find((p) => p.fits && p.limit != null);
              const top = r.paths[0];
              if (best) return `${best.path} (up to ${money(best.limit)})`;
              if (top.limit != null) return `Short by ${money(r.fair_salary - top.limit)}: ${top.path} tops out at ${money(top.limit)}`;
              return "Minimum contract only";
            },
          },
        ]}
      />
      <PayrollTrack levels={m.levels} rows={[{ label: "Now", value: m.payroll_before }, { label: "After", value: m.payroll_after }]} />
      {m.notes.map((n) => (
        <Note key={n}>{n}</Note>
      ))}
    </div>
  );
}

/** The team's books before any move: payroll and distance to each level. */
export function TeamSheetLine({ sheet }: { sheet: TeamSheet }) {
  const tax = sheet.room["Tax line"];
  const apron = sheet.room["First apron"];
  return (
    <StatLine
      stats={[
        { label: "Payroll", value: money(sheet.payroll), help: sheet.dead > 0 ? `Includes ${money(sheet.dead)} of dead money` : "Live contracts and dead money" },
        { label: "Cap status", value: sheet.tier.charAt(0).toUpperCase() + sheet.tier.slice(1) },
        { label: "Tax line", value: tax >= 0 ? `${money(tax)} under` : `${money(-tax)} over`, help: sheet.tax > 0 ? `Estimated tax bill ${money(sheet.tax)}` : undefined },
        { label: "First apron", value: apron >= 0 ? `${money(apron)} under` : `${money(-apron)} over`, help: "Above it, trades can take back only 100% of outgoing salary" },
        { label: "Roster", value: `${sheet.roster} of 15`, help: "Standard contracts; two-way players do not count" },
      ]}
    />
  );
}

/** Player card: his contract year by year against projected value. */
export function ContractPanel({ c }: { c: PlayerContract }) {
  if (c.contract !== "active") {
    return (
      <div className={s.stack}>
        <StatLine
          stats={[
            { label: "Contract", value: c.contract === "two_way" ? "Two-way" : "Free agent" },
            { label: "Wins this season", value: c.wins_now, decimals: 1, help: WINS_HELP },
            ...(c.fair_salary != null ? [{ label: "Fair salary", value: money(c.fair_salary), help: "His projected wins at what teams pay per win today, for one season" }] : []),
          ]}
        />
      </div>
    );
  }
  const opt = (o: string | null) => (o === "player" ? "Player option" : o === "team" ? "Team option" : "");
  return (
    <div className={s.stack}>
      <StatLine
        stats={[
          { label: `Salary, ${seasonLabel(c.seasons[0]?.season ?? 0)}`, value: money(c.salary) },
          { label: "Worth this season", value: money(c.value_now), help: `${fixed(c.wins_now)} projected wins at about ${money(c.per_win)} per win` },
          { label: "Years left", value: c.years != null ? String(c.years) : "n/a", help: "Including this season" },
          { label: "Surplus, rest of deal", value: money(c.surplus, { signed: true }), help: SURPLUS_HELP },
        ]}
      />
      {c.restricted_until && <Note tone="warn">Signed as a free agent this offseason: he cannot be traded until {c.restricted_until}.</Note>}
      <DataTable
        caption="Contract by season"
        rowKey={(r) => String(r.season)}
        rows={c.seasons}
        columns={[
          { key: "s", header: "Season", align: "left", render: (r) => <span className={s.nowrap}>{seasonLabel(r.season)}</span> },
          { key: "p", header: "Salary", render: (r) => money(r.salary) },
          { key: "o", header: "Option", align: "left", render: (r) => opt(r.option) },
          { key: "w", header: "Projected wins", render: (r) => fixed(r.wins), help: "Wins above replacement, aged along the league's aging curve" },
          { key: "v", header: "Worth", render: (r) => money(r.value) },
          { key: "x", header: "Surplus", render: (r) => <span className={r.surplus >= 0 ? s.pos : s.neg}>{money(r.surplus, { signed: true })}</span>, help: "This season counts only the part still to be played" },
        ]}
      />
      <p className={s.footnote}>
        Salaries from Basketball-Reference. A win costs about {money(c.per_win)} this season and is assumed to rise {signed(c.cap_growth * 100, 0)}% a year with the cap.
      </p>
    </div>
  );
}
