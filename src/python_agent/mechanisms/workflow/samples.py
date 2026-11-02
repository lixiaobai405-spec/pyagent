# Adapted from s16_workflow_runtime/code.py; MIT, shareAI Lab.
import json
from .models import WorkflowInputError

DIMENSIONS = ("correctness", "security", "performance", "style")
DEMO_CHANGES = "def load_user(user_id):\n    query = f\"SELECT * FROM users WHERE id = {user_id}\"\n    return db.execute(query).fetchone()\n"

def sample_meta():
    return {"name": "review-changes", "description": "Review changed files across dimensions, verify each finding", "phases": ["Review", "Verify"]}

async def sample_workflow(ctx, args):
    """pipeline over review dimensions (audit -> verify-each), then keep only the
    findings a verifier confirms. The plan is code, not a chat turn."""
    FINDINGS_SCHEMA = {
        "type": "object", "required": ["findings"],
        "properties": {"findings": {"type": "array", "items": {
            "type": "object", "required": ["title", "severity"],
            "properties": {
                "title": {"type": "string"},
                "severity": {
                    "type": "string", "enum": ["high", "medium", "low"]
                },
            }}}},
    }
    VERDICT_SCHEMA = {
        "type": "object", "required": ["isReal", "reason"],
        "properties": {"isReal": {"type": "boolean"}, "reason": {"type": "string"}},
    }


    ctx.phase("Review")
    changes = args.get("changes", "")
    if not isinstance(changes, str):
        raise WorkflowInputError("args.changes must be a string")
    review_input = changes.strip() or "No change context was supplied."

    async def audit(_value, dimension, _idx):
        out = await ctx.agent(
            f"Review this change context for {dimension} issues. "
            "Report only issues supported by the supplied text.\n\n"
            f"{review_input}",
            schema=FINDINGS_SCHEMA, label=f"audit:{dimension}", phase="Review")
        return {"dimension": dimension, "findings": out["findings"]}

    async def verify(audited, dimension, _idx):
        ctx.phase("Verify")
        # Each finding is verified by its own adversarial subagent, concurrently.
        verdicts = await ctx.parallel([
            (lambda f=f: ctx.agent(
                f"Adversarially verify this {dimension} finding against the "
                "supplied change context.\n\n"
                f"Change context:\n{review_input}\n\n"
                f"Finding:\n{json.dumps(f, ensure_ascii=True)}",
                schema=VERDICT_SCHEMA, label=f"verify:{dimension}:{f['title']}", phase="Verify"))
            for f in audited["findings"]])
        confirmed = [f for f, v in zip(audited["findings"], verdicts)
                     if v and v.get("isReal")]
        return {"dimension": dimension, "confirmed": confirmed}

    results = await ctx.pipeline(DIMENSIONS, audit, verify)
    confirmed = [{"dimension": r["dimension"], **f}
                 for r in results if r for f in r["confirmed"]]
    confirmed.sort(key=lambda f: {"high": 0, "medium": 1, "low": 2}.get(f["severity"], 3))
    ctx.log(f"confirmed {len(confirmed)} real finding(s)")
    return {"confirmed": confirmed}
