"""Resolve past decisions and conversation excerpts for a new future."""
from __future__ import annotations

from backend.config.runtime import get_runtime_config

from .branch_history import story_excerpts
from .context_resolver import ContextResolver

_runtime_fg_ctx = get_runtime_config().future_generation_context


def resolve_ancestor_context(
    session_id: str,
    parent_self_id: str,
    storage_path: str,
    *,
    max_conversation_excerpts_per_ancestor: int = _runtime_fg_ctx.max_conversation_excerpts_per_ancestor,
    max_total_excerpts: int = _runtime_fg_ctx.max_total_excerpts,
    include_roles: list[str] | tuple[str, ...] = tuple(_runtime_fg_ctx.include_roles),
    through: float | None = None,
    decision: str = "",
) -> tuple[str, list[str]]:
    """Read only the chosen parent's path, ending at the new fork."""
    resolver = ContextResolver(storage_path)
    branch_name = resolver.find_branch_for_self(session_id, parent_self_id)
    context = resolver.resolve(session_id, branch_name, through=through)

    lines = []
    for card in context.ancestor_cards:
        name = card.get("name", "Unknown")
        goal = card.get("optimizationGoal", card.get("optimization_goal", "?"))
        trade = card.get("tradeOff", card.get("trade_off", "?"))
        lines.append(f"→ {name}: optimized for {goal}, traded {trade}")

    roles = {role.strip().lower() for role in include_roles if isinstance(role, str) and role.strip()}
    excerpts = story_excerpts(
        context.branch_history,
        decision,
        limit=max_total_excerpts,
        per_self=max_conversation_excerpts_per_ancestor,
        roles=roles or {"user", "assistant", "memory"},
    )
    return "\n".join(lines), excerpts
