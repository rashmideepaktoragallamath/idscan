import type { ReactNode } from "react";

/** A card-shaped frame with camera-style corner marks. `scanning` sweeps a light over it. */
export default function Viewfinder({
  children,
  scanning = false,
  active = false,
}: {
  children: ReactNode;
  scanning?: boolean;
  active?: boolean;
}) {
  return (
    <div className={`finder${active ? " finder--active" : ""}${scanning ? " finder--scanning" : ""}`}>
      <span className="finder__corner finder__corner--tl" aria-hidden="true" />
      <span className="finder__corner finder__corner--tr" aria-hidden="true" />
      <span className="finder__corner finder__corner--bl" aria-hidden="true" />
      <span className="finder__corner finder__corner--br" aria-hidden="true" />
      <div className="finder__body">{children}</div>
      {scanning && <span className="finder__sweep" aria-hidden="true" />}
    </div>
  );
}
