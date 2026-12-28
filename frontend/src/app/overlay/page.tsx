import type { Metadata } from "next";
import OverlayHUD from "@/components/OverlayHUD";

export const metadata: Metadata = {
  title: "Path of Assistant — In-Game Overlay",
  description:
    "Path of Exile 2 overlay with Ctrl+C comparison, Alt+E item appraisal, live Client.txt zone and level tracking, and AI chat.",
};

export default function OverlayPage() {
  return <OverlayHUD />;
}
