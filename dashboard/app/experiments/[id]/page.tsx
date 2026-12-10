import { Suspense } from "react";
import { ExperimentView } from "@/components/ExperimentView";

export default function ExperimentPage() {
  return (
    <Suspense fallback={<main><p className="quiet">Loading the experiment.</p></main>}>
      <ExperimentView />
    </Suspense>
  );
}
