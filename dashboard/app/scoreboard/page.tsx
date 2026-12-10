import { BRAND } from "@/lib/brand";
import { ScoreboardView } from "@/components/ScoreboardView";

export const metadata = { title: `Scoreboard | ${BRAND}` };

export default function ScoreboardPage() {
  return <ScoreboardView />;
}
