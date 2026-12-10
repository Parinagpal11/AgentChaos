import { Suspense } from "react";
import { RunView } from "@/components/RunView";

export default function RunPage() {
  return (
    <Suspense fallback={<main><p className="quiet">Loading the run.</p></main>}>
      <RunView />
    </Suspense>
  );
}
