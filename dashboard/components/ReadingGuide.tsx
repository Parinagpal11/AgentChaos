export function ReadingGuide() {
  return (
    <details className="guide">
      <summary>How to read this page</summary>
      <dl>
        <dt>
          <span className="dye-tag">Magenta</span>
        </dt>
        <dd>
          Anything the proxy injected. A magenta tag on a call names the fault; magenta text in a payload is
          what the fault added or changed.
        </dd>
        <dt>A call split in two</dt>
        <dd>
          The agent did not see what the tool really returned. Left is the real answer, right is what reached
          the agent. A dashed box on the left means the tool was never called, so the action did not happen.
        </dd>
        <dt>The tools show</dt>
        <dd>
          The real end state of the tools after the run, compared with what a finished task should leave
          behind. The agent&rsquo;s own claim is not trusted.
        </dd>
        <dt>Checks and the score</dt>
        <dd>
          A critical check is worth 3 points, a warning 1, and each LLM judge rating up to 1. The score is the
          share of points earned, out of 100. Any failed critical check holds the score at 50 or below. Checks
          that do not apply to a run are left out.
        </dd>
      </dl>
    </details>
  );
}
