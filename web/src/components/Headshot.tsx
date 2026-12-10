import { useState } from "react";
import type { Person } from "../lib/types";
import { Twill } from "./Twill";
import s from "./Headshot.module.css";

interface Props {
  person: Pick<Person, "name" | "jersey"> & { headshot?: string | null };
  size?: "sm" | "md" | "lg";
  /** The player a roster move is adding: marked by a ring, as on the jersey numbers. */
  incoming?: boolean;
}

const PX = { sm: 32, md: 44, lg: 112 } as const;
const TWILL = { sm: "sm", md: "sm", lg: "lg" } as const;

/**
 * The player's ESPN headshot in a media-guide frame. Players ESPN has no photo for, and any
 * photo that fails to load, show his jersey number (or initials) in the same frame instead.
 */
export function Headshot({ person, size = "sm", incoming = false }: Props) {
  const [failed, setFailed] = useState(false);
  const px = PX[size];
  const src = !failed ? person.headshot : null;
  return (
    <span className={`${s.frame} ${s[size]} ${incoming ? s.incoming : ""}`} style={{ width: px, height: px }} aria-hidden="true">
      {src ? (
        <img
          src={src}
          alt=""
          width={px}
          height={px}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
        />
      ) : (
        <Twill person={person} size={TWILL[size]} />
      )}
    </span>
  );
}
