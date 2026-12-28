"use client";

import { OverlayJewelSocket } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface JewelSocketListProps {
  sockets: OverlayJewelSocket[];
  selected: string | null;
  locName: (name: string) => string;
  onSelect: (slot: string) => void;
}

interface SocketGroup {
  socket: OverlayJewelSocket;
  slots: string[];
}

/** Sockets with the same cost, way and result are one line. */
function groupSockets(sockets: OverlayJewelSocket[]): SocketGroup[] {
  const groups = new Map<string, SocketGroup>();
  for (const socket of sockets) {
    const key = JSON.stringify([socket.points, socket.replaces, socket.path, socket.dps_pct, socket.ehp_pct]);
    const group = groups.get(key);
    if (group) group.slots.push(socket.slot);
    else groups.set(key, { socket, slots: [socket.slot] });
  }
  return [...groups.values()];
}

function signed(pct: number | null | undefined): string {
  return `${(pct ?? 0) > 0 ? "+" : ""}${pct ?? 0}%`;
}

function pctClass(pct: number | null | undefined): string {
  if (!pct) return "text-[#8f7c77]";
  return pct > 0 ? "text-emerald-300" : "text-rose-300";
}

/** Every socket a copied jewel can go into: what it costs in passive points and what PoB2 says it gives. */
export default function JewelSocketList({ sockets, selected, locName, onSelect }: JewelSocketListProps) {
  const { t } = useI18n();
  return (
    <div className="rounded-lg border border-[#352022] bg-[#110809] p-2.5">
      <div className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-[#b7a39c]">
        {t("jewel.title")}
      </div>
      <div className="space-y-1">
        {groupSockets(sockets).map(({ socket, slots }) => {
          const active = selected !== null && slots.includes(selected);
          const other = socket.elsewhere;
          const pathPct = [
            socket.path_dps_pct ? `${signed(socket.path_dps_pct)} DPS` : "",
            socket.path_ehp_pct ? `${signed(socket.path_ehp_pct)} EHP` : "",
          ].filter(Boolean);
          return (
            <button
              key={socket.slot}
              type="button"
              aria-pressed={active}
              onClick={() => !active && onSelect(socket.slot)}
              className={`block w-full rounded border px-2 py-1.5 text-left text-[11px] leading-snug transition ${
                active
                  ? "border-[#dfba78]/60 bg-[#241612]"
                  : "border-[#2a181a] bg-[#0b0607] hover:border-[#dfba78]/35"
              }`}
            >
              <span className="flex items-baseline justify-between gap-2">
                <span className="text-[#d6c9bf]">
                  {socket.already_socketed
                    ? t("jewel.worn")
                    : socket.points > 0
                    ? t("jewel.cost", { n: socket.points })
                    : socket.replaces
                    ? t("cmp.replaced", { name: locName(socket.replaces) })
                    : t("jewel.empty")}
                  {slots.length > 1 && <span className="text-[#8f7c77]"> ×{slots.length}</span>}
                </span>
                <span className={socket.already_socketed ? "hidden" : "shrink-0 font-mono"}>
                  <span className={pctClass(socket.dps_pct)}>{signed(socket.dps_pct)} DPS</span>
                  <span className="text-[#5d4a46]"> · </span>
                  <span className={pctClass(socket.ehp_pct)}>{signed(socket.ehp_pct)} EHP</span>
                </span>
              </span>
              {socket.path.length > 0 && (
                <span className="mt-0.5 block text-[10px] text-[#8f7c77]">
                  {t("jewel.path", { names: socket.path.map(locName).join(" → ") })}
                  {pathPct.length > 0 && ` (${t("jewel.path_alone", { gain: pathPct.join(", ") })})`}
                </span>
              )}
              {active && other && (
                <span className="mt-0.5 block text-[10px] text-[#c9a86a]">
                  {t("jewel.elsewhere")}{" "}
                  {[
                    other.dps && `${locName(other.dps.name)} ${signed(other.dps.pct)} DPS`,
                    other.ehp && `${locName(other.ehp.name)} ${signed(other.ehp.pct)} EHP`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {!sockets.some((s) => s.already_socketed) && (
        <p className="mt-1.5 text-[10px] leading-snug text-[#8f7c77]">{t("jewel.refresh")}</p>
      )}
    </div>
  );
}
