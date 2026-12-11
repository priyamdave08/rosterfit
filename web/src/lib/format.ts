// Display formatting only. Precision matches what the Streamlit app shows for each field.

export const signed = (x: number | null | undefined, dp = 1): string =>
  x == null || Number.isNaN(x) ? "n/a" : `${x >= 0 ? "+" : ""}${x.toFixed(dp)}`;

export const fixed = (x: number | null | undefined, dp = 1): string =>
  x == null || Number.isNaN(x) ? "n/a" : x.toFixed(dp);

/** Fraction (0.44) to "44%"; one decimal when asked (true shooting, 3P%). */
export const pct = (x: number | null | undefined, dp = 0): string =>
  x == null || Number.isNaN(x) ? "n/a" : `${(x * 100).toFixed(dp)}%`;

export const height = (inches: number | null | undefined): string =>
  inches == null ? "n/a" : `${Math.floor(inches / 12)}'${Math.round(inches % 12)}"`;

export const initials = (name: string): string =>
  name
    .split(/\s+/)
    .filter((p) => !/^(jr\.?|sr\.?|ii|iii|iv)$/i.test(p))
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

export const plural = (n: number, word: string): string => `${n} ${word}${n === 1 ? "" : "s"}`;

/** Dollars to "$41.2M"; signed shows "+$3.1M" / "-$3.1M" for surpluses and changes. */
export const money = (x: number | null | undefined, opts: { signed?: boolean; dp?: number } = {}): string => {
  if (x == null || Number.isNaN(x)) return "n/a";
  const m = Math.abs(x) / 1e6;
  const sign = x < 0 ? "-" : opts.signed ? "+" : "";
  return `${sign}$${m.toFixed(opts.dp ?? 1)}M`;
};

/** 2027 to "2026-27" (seasons are labelled by the year they end). */
export const seasonLabel = (year: number): string => `${year - 1}-${String(year).slice(2)}`;
