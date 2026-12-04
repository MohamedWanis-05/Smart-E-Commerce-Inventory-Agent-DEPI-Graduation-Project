"""
graph.py
========
LangGraph ReAct loop for ONE product review.

The outer run loop (snapshot, iteration, timeouts, report, counters)
stays in agent.py. This module replaces only model <-> tools.
"""
from __future__ import annotations

import json
import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from .agent import (
    _brief,
    _content_text,
    _execute_tool,
    _is_evidence,
    _safe_args,
    _trace,
)
from .inventory_agent_config import MAX_AGENT_STEPS

_BUDGET_MESSAGE = (
    "The tool budget is exhausted. Do not request more tools. "
    "Return your final summary now, based on the observations above."
)


class ReviewState(TypedDict):
    messages: Annotated[list[Any], add_messages]
    rounds: int
    reviewed: bool
    data_issues: Annotated[list[str], operator.add]
    summary: str
    exhausted: bool


def build_review_graph(
    *,
    report: Any,
    product: Any,
    tools_by_name: dict[str, Any],
    model: Any,
    final_model: Any,
    max_steps: int = MAX_AGENT_STEPS,
):
    """Compile the per-product graph. max_steps is injectable for tests."""

    async def agent_node(state: ReviewState) -> dict[str, Any]:
        response = await model.ainvoke(state["messages"])
        update: dict[str, Any] = {"messages": [response]}
        if not (getattr(response, "tool_calls", None) or []):
            update["summary"] = _content_text(response)
        return update

    async def tools_node(state: ReviewState) -> dict[str, Any]:
        response = state["messages"][-1]
        calls = getattr(response, "tool_calls", None) or []
        new_messages: list[ToolMessage] = []
        new_issues: list[str] = []
        reviewed = state["reviewed"]

        for index, call in enumerate(calls):
            observation = await _execute_tool(tools_by_name, call)
            name = call.get("name") or ""

            if _is_evidence(name, observation):
                reviewed = True
            if name == "check_inventory_data" and observation.get("ok"):
                new_issues.extend(observation.get("issues") or [])

            _trace(
                report,
                "TOOL_CALL",
                product_id=product.product_id,
                tool=name,
                arguments=_safe_args(call.get("args")),
                ok=bool(observation.get("ok")),
                error_code=observation.get("error_code"),
                result=_brief(observation),
            )
            new_messages.append(
                ToolMessage(
                    content=json.dumps(observation, default=str),
                    tool_call_id=(
                        call.get("id") or f"call_{state['rounds']}_{index}"
                    ),
                )
            )

        return {
            "messages": new_messages,
            "rounds": state["rounds"] + 1,
            "reviewed": reviewed,
            "data_issues": new_issues,
        }

    async def summarize_node(state: ReviewState) -> dict[str, Any]:
        # No try/except on purpose: a failed final call must propagate as an
        # execution error, never be reported as "completed" or "NO_EVIDENCE".
        messages = [*state["messages"], HumanMessage(content=_BUDGET_MESSAGE)]
        response = await final_model.ainvoke(messages)
        return {
            "summary": _content_text(response) or "Tool budget exhausted.",
            "exhausted": True,
        }

    def after_agent(state: ReviewState) -> str:
        last = state["messages"][-1]
        if not (getattr(last, "tool_calls", None) or []):
            return END
        if state["rounds"] >= max_steps:
            return "summarize"
        return "tools"

    def after_tools(state: ReviewState) -> str:
        # Budget is enforced HERE, not by recursion_limit.
        return "summarize" if state["rounds"] >= max_steps else "agent"

    graph = StateGraph(ReviewState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("summarize", summarize_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent",
        after_agent,
        {"tools": "tools", "summarize": "summarize", END: END},
    )
    graph.add_conditional_edges(
        "tools",
        after_tools,
        {"agent": "agent", "summarize": "summarize"},
    )
    graph.add_edge("summarize", END)
    return graph.compile()