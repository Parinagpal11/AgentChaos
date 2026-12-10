import { Suspense } from "react";
import { CompareView } from "@/components/CompareView";

export default function ComparePage() {
  return (
    <Suspense fallback={<main><p className="quiet">Loading the comparison.</p></main>}>
      <CompareView />
    </Suspense>
  );
}
