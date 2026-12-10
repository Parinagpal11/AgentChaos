import { API_URL } from "@/lib/api";
import type { Backend } from "@/lib/useBackend";

export function BackendNotice({ backend }: { backend: Backend }) {
  if (backend.phase === "up" || backend.phase === "checking") return null;
  if (backend.phase === "waking") {
    return (
      <p className="notice" role="status">
        <span className="pulse" aria-hidden="true" />
        Waking the backend. It sleeps when nobody is using it, so the first load can take up to a minute.
      </p>
    );
  }
  return (
    <p className="notice notice-problem" role="alert">
      The backend at {API_URL} did not answer. Check that it is running, then reload this page.
    </p>
  );
}
