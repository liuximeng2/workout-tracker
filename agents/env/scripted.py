"""Scripted policies: a fixed plan of tool calls, no decisions. Used for tests and the fixed-schedule baseline.

A plan is a list of turns; each turn is a list of (tool, args) calls that run concurrently.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from .environment import Environment

Turn = list[tuple[str, dict[str, Any]]]


class ScriptedPolicy:
    name = "scripted"

    def __init__(self, plan: Iterable[Turn] | Callable[[Environment], Iterable[Turn]]) -> None:
        self.plan = plan

    def run(self, env: Environment) -> str:
        turns = self.plan(env) if callable(self.plan) else self.plan
        for turn in turns:
            reason = env.check_budget()
            if reason:
                return reason
            results = env.call_many(turn)
            if any(r.finish for r in results):
                return "finished"
        return "plan_done"


def oracle_plan(gt_log: dict[str, Any]) -> list[Turn]:
    """Copy the ground truth into the draft (no viewing). For testing the pipeline end to end ONLY:
    it reads the answer, so its scores are an upper bound of the plumbing, not of any agent."""
    turn: Turn = []
    for s in gt_log["sets"]:
        w = s.get("weight") or {}
        args: dict[str, Any] = {"start": s["start"], "end": s["end"], "exercise": s["exercise"],
                                "equipment": s.get("equipment"), "reps": s["reps"]}
        if w.get("per_side") is not None:
            args["per_side_lb"] = w["per_side"]
        elif w.get("value") is not None:
            args["weight_lb"] = w["value"]
        turn.append(("add_set", args))
    for seg in gt_log["segments"]:
        if seg["label"] == "setup":
            turn.append(("label_range", {"start": seg["start"], "end": seg["end"], "label": "setup"}))
    return [turn, [("finish", {})]]


def run_episode(env: Environment, policy: Any, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Start the episode, let the policy act, end it; returns the final §5.2 log."""
    env.start({"policy": getattr(policy, "name", type(policy).__name__), **(config or {})})
    reason = policy.run(env)
    return env.end(reason)
