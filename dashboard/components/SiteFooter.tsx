import { REPO_URL } from "@/lib/api";

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <p>
        The two demo agents are scripted and use no LLM, so their runs repeat exactly. Checks marked LLM judge
        are rated by a model; every other check is a deterministic rule.
      </p>
      <p>
        Runs on this site are public demo data. <a href={REPO_URL}>Source code and documentation on GitHub</a>.
      </p>
    </footer>
  );
}
