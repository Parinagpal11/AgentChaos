# Related tools, checked against their own pages

Checked on 2026-12-10 from each project's public page (PyPI, GitHub or docs site), some of them
stored copies a few weeks old. "No" means the page does not describe it, not that it is impossible.
Re-check before quoting any of this in the submission.

| Tool | Injects faults into tools | Checks the agent's claim against the real end state | Catches an action done twice after a retry | Poisoned tool descriptions / rug pull | Web dashboard |
| --- | --- | --- | --- | --- | --- |
| Flakestorm | yes (timeouts, errors, rate limits, malformed responses); MCP not mentioned | not described | not described | hidden instructions in tool responses yes; descriptions not mentioned | not checked |
| AgentBreak | yes, including MCP tools | no: scores what the agent does after the fault | not described | no (on the roadmap) | no (CLI and a scorecard endpoint) |
| EvalMonkey | partly: faults in tool results via middleware in the agent, plus payload mutations | no: an LLM judge scores against a rubric | no | no | not checked |
| ToolWitness | no: passive verification | checks claims against tool outputs, not against the external system's state | no | no | not checked |
| ours | yes, at the MCP layer, no change to the agent | yes, for the bundled scenarios (ground truth vs the tools' end state) | yes (`duplicate_effects`), plus unverified claims (`blind_claim`) | yes (`tool_faults`) | yes |

Not yet checked: ToolProof, TrueCall, mcp-drill, Ruptor, agentfuzz, BalaganAgent, groundtruth, Assay,
ReliabilityBench (paper), agentchaos-reliability (PyPI, same name as ours).

Positioning that this supports: chaos tools measure how the agent behaves after a fault; truth tools
verify claims on normal runs. Ours injects the fault and then checks the agent's story against what
really happened, including whether a retry did the action twice. Do not claim to be the first or the
only tool at chaos testing or at claim verification; both exist.
