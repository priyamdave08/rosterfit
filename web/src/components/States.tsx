import type { ReactNode } from "react";
import s from "./States.module.css";

/** Loading placeholder shaped like the content it stands in for (no layout shift). */
export function Skeleton({ height = 160, label }: { height?: number; label: string }) {
  return (
    <div className={s.skeleton} style={{ height }} role="status" aria-live="polite">
      <span className={s.skeletonLabel}>{label.endsWith("…") ? label : `${label}…`}</span>
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <div className={s.error} role="alert">
      <p>{message}</p>
      {onRetry && (
        <button type="button" className={s.retry} onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className={s.empty}>{children}</div>;
}

/** Shown for lineups built in a way coaches rarely use, where the rating has the least real evidence. */
export function RareNote({ rare }: { rare: string | null | undefined }) {
  if (!rare) return null;
  return (
    <p className={`${s.note} ${s.warn}`}>
      Rarely played build ({rare}). Few real lineups like this get minutes, and the ones that do are mostly the
      ones that worked, so treat this rating as less certain.
    </p>
  );
}

export function Note({ tone = "info", children }: { tone?: "info" | "warn"; children: ReactNode }) {
  return (
    <p className={`${s.note} ${tone === "warn" ? s.warn : ""}`} role={tone === "warn" ? "alert" : undefined}>
      {children}
    </p>
  );
}
