---
name: agent-builder
description: Use when the user wants to build or understand a minimal Python agent, add its first tool, or see a complete model-to-tool round trip in pyagent.
---

# Build a minimal Python agent

Start with one user request, one tool, and one observable result. Read the runnable example with `load_skill(name="builtin:agent-builder", path="references/minimal-agent.md")`. Run it with the installed `python_agent` package.

1. Choose the smallest operation that demonstrates the goal. Define its inputs, expected result, and permission needs.
2. Make the model request the tool, pass that request to the runtime, and send the result back with the matching tool call ID. Derive the final answer from the result.
3. Run the example with the project's Python environment. Check the tool name, call ID, and returned value before replacing the simulated model with an existing configured provider.
4. Add more tools, state, or extra model calls when a concrete requirement needs them. Keep the one-tool example as a check on the basic loop.
