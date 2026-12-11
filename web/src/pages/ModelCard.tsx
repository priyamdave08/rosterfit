import { useQuery } from "@tanstack/react-query";
import { get } from "../lib/api";
import { ORDINAL } from "../lib/color";
import { useTeam } from "../lib/team";
import type { ModelCard } from "../lib/types";
import { money } from "../lib/format";
import { Legend, LineChart } from "../components/Charts";
import { LeadSection, PageHeader, Section } from "../components/Controls";
import { DataTable } from "../components/DataTable";
import { StatLine } from "../components/StatLine";
import { ErrorState, Skeleton } from "../components/States";
import s from "./Page.module.css";

const n = (x: unknown) => (typeof x === "number" ? x : NaN);

export function ModelCardPage() {
  const { meta } = useTeam();
  const card = useQuery({ queryKey: ["model-card"], queryFn: () => get<ModelCard>("/model-card"), staleTime: Infinity });
  if (card.error) return <ErrorState error={card.error} onRetry={() => card.refetch()} />;
  if (!card.data) return <Skeleton height={600} label="Loading model card" />;
  const lm = card.data.lineup_model;
  const pm = card.data.prospect_model;
  // Trajectory groups, worst to best, coloured on the same cold-to-warm scale as career paths.
  const tierNames = (pm.tier_names as string[] | undefined) ?? card.data.trajectory_groups.map((g) => g.name);
  const groups = [...card.data.trajectory_groups].sort((a, b) => tierNames.indexOf(a.name) - tierNames.indexOf(b.name));
  const color = (name: string) => ORDINAL[Math.max(0, tierNames.indexOf(name))] ?? "var(--slate)";
  const legend = [...groups].reverse().map((g) => ({ name: g.name, color: color(g.name) }));
  const translate = Object.entries(pm)
    .filter(([k]) => k.startsWith("translate_r_"))
    .map(([k, v]) => ({ stat: meta?.labels.profile[k.replace("translate_r_", "")] ?? k.replace("translate_r_", ""), r: n(v) }))
    .sort((a, b) => b.r - a.r);
  const comp = [
    { metric: "P(hit) AUC", stats: pm.hit_auc_stats, slot: pm.hit_auc_pick },
    { metric: "P(hit) AUC, 1st round only", stats: pm.hit_auc_stats_round1, slot: pm.hit_auc_pick_round1 },
    { metric: "P(bust) AUC", stats: pm.bust_auc_stats, slot: pm.bust_auc_pick },
    { metric: "Expected-value Spearman ρ", stats: pm.ev_spearman_stats, slot: pm.ev_spearman_pick },
  ];
  return (
    <>
      <PageHeader title="Model Card" />
      <LeadSection title="Lineup efficiency model" description="How the two models are trained, and how well they predict on seasons and draft classes they never saw.">
        <div className={s.prose}>
          <p>
            Predicts a lineup's offensive and defensive rating (per 100 possessions, vs league average) from the five players' <strong>prior-season</strong> profiles. Trained on every
            team-season since 2011-12 (a team-season is the minutes-weighted average of the lineups it played). Ridge + gradient boosting blend, validated{" "}
            <strong>leave-one-season-out</strong>.
          </p>
        </div>
        <StatLine
          stats={[
            { label: "Net rating R²", value: lm.net_r2, decimals: 2, delta: `${(lm.net_r2 - lm.net_r2_bpm_baseline >= 0 ? "+" : "")}${(lm.net_r2 - lm.net_r2_bpm_baseline).toFixed(2)} vs BPM-only`, help: "Out of sample. Baseline: average player BPM alone." },
            { label: "Offense R²", value: lm.off_rtg_rel_r2_blend, decimals: 2, delta: `${(lm.off_rtg_rel_r2_blend - lm.off_rtg_rel_r2_bpm_baseline >= 0 ? "+" : "")}${(lm.off_rtg_rel_r2_blend - lm.off_rtg_rel_r2_bpm_baseline).toFixed(2)} vs BPM-only` },
            { label: "Defense R²", value: lm.def_rtg_rel_r2_blend, decimals: 2, delta: `${(lm.def_rtg_rel_r2_blend - lm.def_rtg_rel_r2_bpm_baseline >= 0 ? "+" : "")}${(lm.def_rtg_rel_r2_blend - lm.def_rtg_rel_r2_bpm_baseline).toFixed(2)} vs BPM-only` },
          ]}
        />
        {typeof lm.lineup_n === "number" && <RealLineupCheck lm={lm} />}
      </LeadSection>
      <Section title="Prospect outcome model">
        <div className={s.prose}>
          <p>
            <strong>Outcome definition (latent trajectories).</strong> A group-based finite mixture model is fit to every draftee's four-season path of VORP and minutes. BIC picks the
            number of groups; each group is named from its mean path. <em>Bust</em> = groups out of the league by year 4. <em>Hit</em> = groups averaging 1.5 or more VORP over four seasons.
          </p>
        </div>
        <div className={s.pair} style={{ marginTop: 0 }}>
          <LineChart title="Mean minutes by NBA season" yLabel="Minutes" xLabels={["1", "2", "3", "4"]} series={groups.map((g) => ({ name: g.name, color: color(g.name), values: g.mean_mp_path }))} />
          <LineChart title="Mean VORP by NBA season" yLabel="VORP" xLabels={["1", "2", "3", "4"]} series={groups.map((g) => ({ name: g.name, color: color(g.name), values: g.mean_vorp_path }))} />
        </div>
        <Legend items={legend} />
        <p className={s.hint}>Groups are coloured from best (warm) to worst (cool).</p>
        <DataTable
          caption="Prospect model accuracy vs draft slot"
          rowKey={(r) => r.metric}
          rows={comp}
          columns={[
            { key: "m", header: "Metric", align: "left", render: (r) => r.metric },
            { key: "s", header: "College stats only", render: (r) => n(r.stats).toFixed(3) },
            { key: "d", header: "Draft slot only", render: (r) => n(r.slot).toFixed(3) },
          ]}
        />
        <div className={s.prose}>
          <p>
            <strong>How to read this.</strong> Draft slot is a strong signal because it encodes scouting, medicals and interviews, and because teams give high picks more minutes. College
            stats alone <strong>rank first-round outcomes better than the actual draft order did</strong> and predict 4-year value better than slot, but slot is still better at predicting
            who washes out of the league (second-round contracts are non-guaranteed).
          </p>
        </div>
      </Section>
      <Section title="College to NBA translation" description="Out-of-sample correlation between each projected stat and the player's actual early-career NBA number.">
        <DataTable
          caption="Translation accuracy by stat"
          rowKey={(r) => r.stat}
          rows={translate}
          columns={[
            { key: "s", header: "Stat", align: "left", render: (r) => r.stat },
            {
              key: "r",
              header: "Correlation (r)",
              sortValue: (r) => r.r,
              render: (r) => (
                <span className={s.inlineNums} style={{ gap: 10, justifyContent: "flex-end" }}>
                  <span aria-hidden="true" style={{ width: 160, height: 8, background: "var(--surface-sunk)", borderRadius: 1, overflow: "hidden" }}>
                    <span style={{ display: "block", width: `${Math.max(0, r.r) * 100}%`, height: "100%", background: "var(--slate)" }} />
                  </span>
                  {r.r.toFixed(2)}
                </span>
              ),
            },
          ]}
        />
      </Section>
      {card.data.value_model && <ValueModel vm={card.data.value_model} />}
      <details className={s.details}>
        <summary>All metrics (raw)</summary>
        <pre className={`${s.raw} scroll-area`} data-lenis-prevent tabIndex={0} aria-label="All metrics as raw JSON">
          {JSON.stringify({ lineup: lm, prospect: pm }, null, 2)}
        </pre>
      </details>
    </>
  );
}

/** How the team-season model holds up on real five-man lineups, and what was corrected. */
function RealLineupCheck({ lm }: { lm: Record<string, unknown> }) {
  const signed = (x: unknown) => `${n(x) >= 0 ? "+" : ""}${n(x).toFixed(1)}`;
  const rows = [
    ...[0, 1, 2, 3].map((k) => ({ k: `${k} non-shooter${k === 1 ? "" : "s"}`, key: `${k}_non_shooters` })),
    ...[0, 1, 2].map((k) => ({ k: k === 2 ? "2+ bigs" : `${k} big${k === 1 ? "" : "s"}`, key: `${k}_bigs` })),
  ].map((r) => ({ k: r.k, before: lm[`lineup_bias_${r.key}_uncorrected`], after: lm[`lineup_bias_${r.key}_corrected`] }));
  return (
    <div className={s.subsection}>
      <h3>Checked on real lineups</h3>
      <div className={s.prose}>
        <p>
          The model never sees a real lineup, so it is checked on {n(lm.lineup_n).toLocaleString()} real five-man units with 300 or more possessions since 2012 (
          {Math.round(n(lm.lineup_possessions) / 1000).toLocaleString()}k possessions, from stats.nba.com). Each season&apos;s lineups are predicted by a model that never saw that season.
        </p>
        <p>
          <strong>Selection bias.</strong> Playing time is earned, so the non-shooters who log minutes in team-season data are the ones good enough to justify the spacing cost. Left
          alone, the model learned that non-shooters help and over-rated lineups with two or three of them. Spacing features are now constrained to the direction
          basketball says, and a cost of {signed(lm.lineup_correction_net_per_non_shooter)} net per extra non-shooter is applied.
        </p>
        <p>
          <strong>Two bigs.</strong> Two-big units with 300+ possessions beat the model, but only because coaches keep the ones that work. Counting every lineup with 25 or
          more possessions ({Math.round(n(lm.lineup_n_fit) / 1000).toLocaleString()}k lineups), including the ones that were tried and dropped, they fall{" "}
          {Math.abs(n(lm.lineup_correction_net_two_big)).toFixed(1)} short of it, so that cost is applied. Both costs are measured on that same set of lineups. Only
          effects that lower a rating are applied: no-big units beat the model by {signed(lm.lineup_effect_net_no_big)}, but coaches choose when to go small, so that
          edge is not credited.
        </p>
      </div>
      <StatLine
        stats={[
          { label: "Correlation, model", value: n(lm.lineup_corr_model), decimals: 2, help: "Possession-weighted, predicted vs actual net rating on real lineups" },
          { label: "Correlation, talent only", value: n(lm.lineup_corr_talent), decimals: 2, help: "Average player BPM alone, the same way" },
          { label: "Before the fix", value: n(lm.lineup_corr_model_uncorrected), decimals: 2, help: "The model without sign constraints or the construction costs" },
        ]}
      />
      <DataTable
        caption="Average error on real lineups with 25+ possessions, by construction"
        rowKey={(r) => r.k}
        rows={rows}
        columns={[
          { key: "k", header: "Lineup", align: "left", render: (r) => r.k },
          { key: "b", header: "Error before", render: (r) => signed(r.before), help: "Actual minus predicted net rating, possession-weighted. Negative = over-rated." },
          { key: "a", header: "Error after", render: (r) => signed(r.after) },
        ]}
      />
    </div>
  );
}

/** Contract value: how a player's production is priced and how well the projection holds up. */
function ValueModel({ vm }: { vm: NonNullable<ModelCard["value_model"]> }) {
  const bt = vm.backtest;
  const curve = vm.aging_curve.filter((r) => r.age <= 37);
  return (
    <Section title="Contract value model" description="Prices every contract against projected production, for the Signings and Trades page and player cards.">
      <div className={s.prose}>
        <p>
          <strong>Production.</strong> Wins above replacement = 2.7 x (BPM + 2) x minutes / 3,936, Basketball-Reference&apos;s VORP conversion. BPM is projected from the last three
          full seasons and this one, weighted toward recent minutes and pulled toward league average when the sample is small, then aged along the curve below.
        </p>
        <p>
          <strong>Price.</strong> League payroll above the minimum salary divided by the wins it buys gives what teams pay per win today: about {money(vm.per_win)} across{" "}
          {vm.contracts} contracts. Surplus is value minus salary for each remaining season, with options used by whoever holds them.
        </p>
        <p>
          <strong>Limits.</strong> Box plus/minus misses much of defense and the value of high-usage scoring, and missed games come only through expected minutes, so treat
          single-player numbers as a starting point, not a verdict.
        </p>
      </div>
      {bt && (
        <StatLine
          stats={[
            { label: "Projection error", value: bt.mae_projection, decimals: 2, help: `Mean absolute error in BPM, minutes-weighted, ${bt.seasons}, ${bt.n.toLocaleString()} player-seasons` },
            { label: "Last season only", value: bt.mae_last_season, decimals: 2, help: "Same test, predicting each player's BPM to equal last season's" },
            { label: "Error reduction", value: (1 - bt.mae_projection / bt.mae_last_season) * 100, decimals: 0, suffix: "%" },
            { label: "Price of a win", value: money(vm.per_win) },
          ]}
        />
      )}
      <div className={s.pair} style={{ marginTop: 0 }}>
        <LineChart
          title="Aging curve: expected BPM change in the next season"
          yLabel="BPM change"
          xLabels={curve.map((r) => String(r.age))}
          series={[{ name: "BPM change", color: "var(--slate)", values: curve.map((r) => r.delta) }]}
        />
        {bt && (
          <DataTable
            caption="Backtest by season (out of sample)"
            rowKey={(r) => String(r.season)}
            rows={bt.by_season}
            columns={[
              { key: "s", header: "Season", align: "left", render: (r) => `${r.season - 1}-${String(r.season).slice(2)}` },
              { key: "n", header: "Players", render: (r) => r.n },
              { key: "l", header: "Last season only", render: (r) => r.last_season.toFixed(2) },
              { key: "p", header: "Projection", render: (r) => r.projection.toFixed(2) },
            ]}
          />
        )}
      </div>
    </Section>
  );
}
