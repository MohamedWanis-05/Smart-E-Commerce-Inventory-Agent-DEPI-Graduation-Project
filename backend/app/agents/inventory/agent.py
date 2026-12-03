"""
agent.py
========
ReAct Inventory Agent (Option C: agentic path only).

Guarantees:
    * The backend loads the snapshot and iterates every product.
    * A product is only "completed" when the stock analysis actually ran
      (directly, or inside a successful write tool). A data issue recorded
      by check_inventory_data alone leaves the product "incomplete".
    * MAX_AGENT_STEPS counts tool rounds, not tool calls. Multiple tool
      calls in one model response count as one round.
    * After the last tool round, one final model call (without tools) is
      always allowed so the model can summarise the last observation.
    * Actions recorded before a timeout are still included in the report.
    * The total timeout starts at the beginning of arun(), before the
      snapshot is loaded.

Concurrency:
    RunContext is mutable per run, so products are processed sequentially.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from . import inventory_agent_config as cfg
from . import prompts
from ...services.inventory_service import InventoryDataPort
from .inventory_tools import RunContext, build_inventory_tools

log = logging.getLogger("inventory_agent")


@dataclass
class ReviewReport:
    """Final result of one full inventory review."""

    status: str = "completed"          # completed / partial / timeout / failed
    products_attempted: int = 0
    products_checked: int = 0          # completed with evidence only
    alerts_created: int = 0
    drafts_created: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    summary: str = ""
    trace: list[dict[str, Any]] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready representation for the API layer."""
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _trace(report: ReviewReport, step: str, **data: Any) -> None:
    report.trace.append({"step": step, **data})


def _product_context(product: Any) -> str:
    """Compact facts injected into the prompt (no daily_sales array)."""
    return "\n".join([
        f"product_id: {product.product_id}",
        f"sku: {product.sku}",
        f"name: {product.name}",
        f"quantity_on_hand: {product.quantity_on_hand}",
        f"quantity_reserved: {product.quantity_reserved}",
        f"available: {product.quantity_on_hand - product.quantity_reserved}",
        f"supplier_id: {product.supplier_id}",
        f"lead_time_days: {product.lead_time_days}",
        f"pack_size: {product.pack_size}",
        f"sales_history_days: {len(product.daily_sales)}",
    ])


def _content_text(message: Any) -> str:
    """Extract plain text from an AI message, safely."""
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                parts.append(str(part.get("text", "")))
            else:
                parts.append(str(part))
        return " ".join(p for p in parts if p).strip()
    return str(content).strip()


def _safe_args(args: Any) -> dict[str, Any]:
    """Trace-safe copy of tool arguments."""
    if not isinstance(args, dict):
        return {}
    safe: dict[str, Any] = {}
    for key, value in args.items():
        if key == "reason" and isinstance(value, str):
            safe[key] = value[:200]
        else:
            safe[key] = value
    return safe


def _brief(observation: dict[str, Any]) -> dict[str, Any]:
    """Short, human-readable tool result for the trace."""
    if not observation.get("ok"):
        return {"error_code": observation.get("error_code")}

    analysis = observation.get("analysis")
    if isinstance(analysis, dict):
        return {
            "severity": analysis.get("severity"),
            "available": analysis.get("available"),
        }
    if "alert_id" in observation:
        return {"alert_id": observation["alert_id"]}
    if "purchase_order_id" in observation:
        return {"purchase_order_id": observation["purchase_order_id"]}
    if "issues" in observation:
        return {
            "is_clean": observation.get("is_clean"),
            "issues": observation.get("issues"),
        }
    if "direction" in observation:
        return {
            "direction": observation.get("direction"),
            "change_percent": observation.get("change_percent"),
        }
    return {}


def _is_evidence(tool_name: str, observation: dict[str, Any]) -> bool:
    """A product counts as reviewed only when the analysis actually ran.

    The write tools recompute the analysis internally, so a successful write
    is evidence too. A bare check_inventory_data observation is not: it
    records a data problem, it does not review the stock.
    """
    if not observation.get("ok"):
        return False
    return tool_name in {"analyze_stock", "create_alert", "create_po_draft"}


def _build_summary(report: ReviewReport) -> str:
    """Counts come from the backend; the LLM only contributes per-product text."""
    lines = [
        f"Reviewed {report.products_checked}/{report.products_attempted} product(s): "
        f"{report.alerts_created} alert(s), {report.drafts_created} PO draft(s)."
    ]
    for item in report.results:
        summary = (item.get("summary") or "").strip()
        if summary:
            lines.append(
                f"- {item.get('sku', item.get('product_id'))}: {summary}"
            )
    if report.unresolved:
        lines.append("Unresolved: " + "; ".join(report.unresolved))
    if len(lines) > 25:
        lines = lines[:25] + ["..."]
    return "\n".join(lines)


async def _execute_tool(tools_by_name: dict[str, Any],
                        call: dict[str, Any]) -> dict[str, Any]:
    """Run one requested tool and always return a JSON-safe observation."""
    name = call.get("name")
    if not isinstance(name, str) or not name:
        return {"ok": False, "error_code": "INVALID_TOOL_CALL"}

    raw_args = call.get("args")
    if raw_args is None:
        args: dict[str, Any] = {}
    elif isinstance(raw_args, dict):
        args = raw_args
    elif isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
        except json.JSONDecodeError:
            return {"ok": False, "error_code": "INVALID_ARGUMENTS"}
        if not isinstance(parsed, dict):
            return {"ok": False, "error_code": "INVALID_ARGUMENTS"}
        args = parsed
    else:
        return {"ok": False, "error_code": "INVALID_ARGUMENTS"}

    tool = tools_by_name.get(name)
    if tool is None:
        log.warning("model requested unknown tool %r", name)
        return {"ok": False, "error_code": "TOOL_NOT_ALLOWED"}

    try:
        result = await tool.ainvoke(args)
    except Exception:
        log.exception("tool %s failed", name)
        return {"ok": False, "error_code": "TOOL_FAILED"}

    return result if isinstance(result, dict) else {"ok": True, "data": result}


class InventoryRunner:
    """Wires tools + LLM and runs one full review."""

    def __init__(self, port: InventoryDataPort, model: Any, today_fn=date.today):
        self._port = port
        self._model = model
        self._today = today_fn

    # -- sync entry point (APScheduler / worker threads) -------------------
    def run(self, goal: str = prompts.INVENTORY_AGENT_GOAL) -> ReviewReport:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.arun(goal))
        raise RuntimeError(
            "InventoryRunner.run() cannot be called inside a running event loop. "
            "Use 'await runner.arun(...)' from an async endpoint instead."
        )

    # -- one product: bounded ReAct loop ----------------------------------
    async def _review_product(
        self,
        model: Any,
        final_model: Any,
        tools_by_name: dict[str, Any],
        product: Any,
        goal: str,
        report: ReviewReport,
    ) -> tuple[str, str, str | None, list[str]]:
        """Return (summary, status, error_code, data_issues).

        status is "completed" only when the stock analysis actually ran
        (directly, or inside a successful write tool).
        """
        messages: list[Any] = [
            SystemMessage(
                content=prompts.build_product_system_prompt(
                    goal,
                    prompts.INVENTORY_AGENT_POLICIES,
                    _product_context(product),
                )
            ),
            HumanMessage(content=prompts.build_product_user_prompt(product)),
        ]

        reviewed = False
        data_issues: list[str] = []
        rounds = 0

        while rounds < cfg.MAX_AGENT_STEPS:
            response = await model.ainvoke(messages)
            messages.append(response)

            tool_calls = getattr(response, "tool_calls", None) or []
            if not tool_calls:
                summary = _content_text(response)
                if reviewed:
                    return (summary or "Review completed.", "completed",
                            None, data_issues)
                error = "DATA_ISSUE" if data_issues else "NO_EVIDENCE"
                return (summary or "No evidence gathered.", "incomplete",
                        error, data_issues)

            rounds += 1
            for index, call in enumerate(tool_calls):
                observation = await _execute_tool(tools_by_name, call)
                name = call.get("name") or ""

                if _is_evidence(name, observation):
                    reviewed = True

                if name == "check_inventory_data" and observation.get("ok"):
                    data_issues.extend(observation.get("issues") or [])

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

                messages.append(
                    ToolMessage(
                        content=json.dumps(observation, default=str),
                        tool_call_id=call.get("id") or f"call_{rounds}_{index}",
                    )
                )

        # Tool budget exhausted: one final answer call without tools.
        messages.append(
            HumanMessage(content=(
                "The tool budget is exhausted. Do not request more tools. "
                "Return your final summary now, based on the observations above."
            ))
        )
        final_response = await final_model.ainvoke(messages)
        summary = _content_text(final_response) or "Tool budget exhausted."

        if reviewed:
            return summary, "completed", None, data_issues
        error = "DATA_ISSUE" if data_issues else "MAX_STEPS"
        return summary, "incomplete", error, data_issues

    # -- async entry point (FastAPI) --------------------------------------
    async def arun(self, goal: str = prompts.INVENTORY_AGENT_GOAL) -> ReviewReport:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + cfg.TOTAL_TIMEOUT_SECONDS

        report = ReviewReport(started_at=_now())
        ctx = RunContext(self._port, self._today())

        # 0) Snapshot timeout is part of the total budget.
        remaining = deadline - loop.time()
        if remaining <= 0:
            report.status = "timeout"
            report.unresolved.append("TOTAL_TIMEOUT_REACHED")
            report.summary = _build_summary(report)
            report.finished_at = _now()
            _trace(report, "DONE", status=report.status)
            return report

        try:
            snapshot = await asyncio.wait_for(
                asyncio.to_thread(ctx.load_snapshot),
                timeout=remaining,
            )
        except asyncio.TimeoutError:
            report.status = "timeout"
            report.unresolved.append("SNAPSHOT_TIMEOUT")
            report.summary = _build_summary(report)
            report.finished_at = _now()
            _trace(report, "DONE", status=report.status)
            return report
        except Exception:
            log.exception("snapshot failed")
            report.status = "failed"
            report.unresolved.append("SNAPSHOT_UNAVAILABLE")
            report.summary = _build_summary(report)
            report.finished_at = _now()
            _trace(report, "DONE", status=report.status)
            return report

        _trace(report, "SNAPSHOT", ok=snapshot.ok, error_code=snapshot.error_code)
        if not snapshot.ok:
            report.status = "failed"
            report.unresolved.append(snapshot.error_code or "SNAPSHOT_UNAVAILABLE")
            report.summary = _build_summary(report)
            report.finished_at = _now()
            _trace(report, "DONE", status=report.status)
            return report

        # 1) Bind tools ONCE, on the SAME ctx that loaded the snapshot.
        tools = build_inventory_tools(ctx)
        tools_by_name = {tool.name: tool for tool in tools}
        model = self._model.bind_tools(tools)
        final_model = self._model

        products = list(ctx.products.values())
        timed_out = False

        # 2) Deterministic iteration: every snapshot product gets a review.
        for product in products:
            remaining = deadline - loop.time()
            if remaining <= 0:
                timed_out = True
                report.unresolved.append("TOTAL_TIMEOUT_REACHED")
                _trace(report, "TOTAL_TIMEOUT")
                break

            report.products_attempted += 1
            action_start = len(ctx.actions)
            _trace(report, "PRODUCT_START", product_id=product.product_id)

            summary = ""
            product_status = "failed"
            product_error: str | None = None
            data_issues: list[str] = []

            try:
                (summary, product_status, product_error,
                 data_issues) = await asyncio.wait_for(
                    self._review_product(
                        model, final_model, tools_by_name, product, goal, report
                    ),
                    timeout=min(cfg.AGENT_TIMEOUT_SECONDS, remaining),
                )
            except asyncio.TimeoutError:
                product_status = "timeout"
                product_error = "TIMEOUT"
                report.unresolved.append(f"{product.product_id}: TIMEOUT")
            except Exception as exc:
                product_status = "failed"
                product_error = exc.__class__.__name__
                report.unresolved.append(
                    f"{product.product_id}: {product_error}"
                )
                log.exception("product %s failed", product.product_id)
            finally:
                # Always capture actions, even on timeout or failure.
                actions = ctx.actions[action_start:]

            if product_status == "completed":
                report.products_checked += 1
            else:
                report.failed.append({
                    "product_id": product.product_id,
                    "error_code": product_error or "INCOMPLETE",
                })
                report.unresolved.append(
                    f"{product.product_id}: {product_error or 'INCOMPLETE'}"
                )

            for issue in data_issues:
                report.unresolved.append(
                    f"{product.product_id}: data_issue:{issue}"
                )

            report.results.append({
                "product_id": product.product_id,
                "sku": product.sku,
                "status": product_status,
                "summary": summary,
                "data_issues": data_issues,
                "actions": actions,
            })
            _trace(
                report,
                "PRODUCT_DONE",
                product_id=product.product_id,
                status=product_status,
                actions=len(actions),
                data_issues=data_issues,
            )

        # 3) Counts and status come from backend state, not LLM text.
        report.alerts_created = ctx.alerts_created
        report.drafts_created = ctx.drafts_created

        if timed_out:
            report.status = "timeout"
        elif report.failed and len(report.failed) == report.products_attempted:
            report.status = "failed"
        elif report.failed or report.unresolved:
            report.status = "partial"
        else:
            report.status = "completed"

        report.summary = _build_summary(report)
        report.finished_at = _now()
        _trace(
            report,
            "DONE",
            status=report.status,
            attempted=report.products_attempted,
            checked=report.products_checked,
            alerts=report.alerts_created,
            drafts=report.drafts_created,
            failed=len(report.failed),
            unresolved=len(report.unresolved),
        )
        return report

# """
# WHAT THIS FILE DOES
#     The Inventory Agent's workflow.
#     It runs on a schedule (or when an admin asks) with NO user message.

# PIPELINE (run_cycle)
#     1. get_inventory_snapshot        read all products
#     2. analyze_stock (per product)   deterministic math -> severity, qty, dates
#     3. write the reason text         LLM if available, else template
#        + guardrail                   LLM text may not contain numbers we did not give it
#     4. create_alert                  for every product with a severity
#     5. create_purchase_order_draft   approved by the admin. only for high / critical AND a linked supplier
#     6. return a CycleReport          counts + warnings + trace

# WHERE THE LLM IS USED
#     ONLY in step 3 (wording). Quantities, severities and dates come from code.
#     If the LLM fails or lies about numbers we fall back to the template.

# TRACE
#     CycleReport.trace records THINK / ACT / OBSERVE / ANALYZE / DONE steps,
#     so the admin dashboard can show exactly what happened in one run.
# """

# from __future__ import annotations

# """
# The statement `from __future__ import annotations` postpones
# the evaluation of type annotations.

# Normally, Python evaluates type annotations when a function
# or class is defined. This can cause a NameError if a type
# is referenced before it has been defined.

# Example without postponed annotations:

#     class InventoryAgent:
#         def get_report(self) -> CycleReport:
#             ...

#     class CycleReport:
#         ...

# Python may raise a NameError because CycleReport has not
# been defined when get_report() is declared.

# With `from __future__ import annotations`:
# The annotation is stored in a postponed form, so Python
# does not need to resolve CycleReport immediately.
# """

# import logging
# import math
# import re
# from typing import Callable

# from . import prompts
# from ...services.inventory_service import ProductStockData, StockAnalysis
# from .registry import dispatch_tool
# from .tools import InventoryTools, ToolResult


# # Create a logger for this agent so warnings and errors can be identified
# # separately from logs produced by other parts of the application.
# log = logging.getLogger("inventory_agent")


# # A function that receives a system prompt and a user prompt,
# # sends them to the LLM, and returns the generated text as a response.
# LLMCall = Callable[[str, str], str]


# class CycleReport:
#     """
#     Summary of one agent run.

#     The agent returns this object after completing the inventory cycle.
#     The backend, logs, tests, or admin dashboard can use these fields
#     to understand what happened during the run.
#     """
#     def __init__(self):
#         # Initialize the counters to zero.
#         self.products_checked = 0
#         self.alerts_created = 0
#         self.drafts_created = 0

#         # Create empty lists to store skipped items, errors, and execution details.
#         self.skipped = []
#         self.errors = []
#         self.trace = []


# def _record(report: CycleReport, step: str, **data) -> None:
#     """
#     Append one event to the execution trace.

#     Keeping trace events as dictionaries allows each step to include
#     different details, such as tool name, product ID, success status,
#     or error code, without changing the CycleReport structure.
#     """

#     # Store the step name together with its additional event details.
#     report.trace.append({"step": step, **data})


# # --------------------------------------------------------------------------
# # Reason text: deterministic template + optional LLM + guardrail
# # --------------------------------------------------------------------------

# def template_reason(product: ProductStockData, a: StockAnalysis) -> str:
#     """
#     Build a reason using facts calculated by the inventory service.

#     This template is used when:
#     - No LLM is configured.
#     - The LLM request fails.
#     - The LLM returns invalid or ungrounded text.

#     It also provides the trusted facts used by the number guardrail.
#     """

#     # Infinite days of cover means there is no recent sales velocity
#     # available to estimate how quickly the stock will run out.
#     cover = "no recent sales" if math.isinf(a.days_of_cover) \
#         else f"{a.days_of_cover:.1f} days of cover"

#     # Build the reason from values already calculated by the system.
#     # The LLM does not calculate these inventory numbers.
#     text = (f"{product.name} (SKU {product.sku}): {a.available} units available, "
#             f"selling {a.velocity:.1f} units per day, {cover}. "
#             f"Reorder point is {a.reorder_point} and supplier lead time is "
#             f"{a.lead_time_days} days.")

#     # Include the predicted stockout date only when the analysis
#     # predicts a stockout before the supplier can restock.
#     if a.predicted_stockout_date and a.stockout_before_restock:
#         text += (f" Predicted stockout on {a.predicted_stockout_date.isoformat()}, "
#                  f"before a restock could arrive.")

#     # Warn the reader when the sales history is too short
#     # to make a highly reliable estimate.
#     if a.low_confidence:
#         text += " Low confidence: less than 14 days of sales history."

#     return text


# # This regular expression extracts integer and decimal numbers from text.
# # It is used to check whether the LLM introduced unsupported numbers.
# _NUMBER = re.compile(r"\d+(?:\.\d+)?")


# def numbers_are_grounded(llm_text: str, facts_text: str) -> bool:
#     """
#     Check that every number in the LLM response also exists in the facts.

#     This is a simple guardrail against the LLM inventing quantities,
#     dates, or other numeric values in the inventory explanation.
#     """

#     # Convert the numbers in each text into sets.
#     # A set makes repeated occurrences of the same number irrelevant.
#     llm_numbers = set(_NUMBER.findall(llm_text))
#     facts_numbers = set(_NUMBER.findall(facts_text))

#     # The LLM is accepted only if it did not introduce new numbers.
#     return llm_numbers <= facts_numbers  # in sets, <= means "is subset of"


# def write_reason(
#     product: ProductStockData,
#     a: StockAnalysis,
#     llm_call: LLMCall | None,
# ) -> str:
#     """
#     Return the human-readable reason for an inventory alert.

#     The deterministic template is always created first.
#     The LLM is optional and is used only to improve the wording.
#     """

#     facts = template_reason(product, a)

#     # If no LLM is configured, return the deterministic template.
#     # This is useful for tests, demos, and offline execution.
#     if llm_call is None:
#         return facts

#     try:
#         # Ask the LLM to rewrite the facts into a readable explanation.
#         text = llm_call(
#             prompts.REASON_SYSTEM_PROMPT,
#             prompts.build_reason_user_prompt(facts),
#         ).strip()

#     except Exception:  # timeout, rate limit, network...
#         log.warning(
#             "LLM failed for product %s, using template",
#             product.product_id,
#         )
#         return facts

#     # Reject empty responses and responses containing numbers
#     # that were not present in the trusted facts.
#     if not text or not numbers_are_grounded(text, facts):
#         log.warning(
#             "LLM reason rejected for product %s, using template",
#             product.product_id,
#         )
#         return facts

#     # Return the LLM wording only after it passes the guardrail.
#     return text


# # --------------------------------------------------------------------------
# # The agent
# # --------------------------------------------------------------------------

# class InventoryAgent:
#     def __init__(
#         self,
#         tools: InventoryTools,
#         llm_call: LLMCall | None = None,
#     ):
#         # Tools contain the operations the agent is allowed to perform,
#         # such as reading inventory, creating alerts, and drafting POs.
#         self._tools = tools

#         # Optional LLM function used only for writing alert explanations.
#         self._llm_call = llm_call

#     def _call(self, name: str, **kwargs) -> ToolResult:
#         """
#         Execute a tool through the central registry.
#         """
#         return dispatch_tool(self._tools, name, **kwargs)

#     def run_cycle(self) -> CycleReport:
#         """
#         Run one complete inventory monitoring cycle.

#         This method does not receive a user message.
#         It reads inventory, analyzes each product, and performs
#         the required alert and purchase-order actions.
#         """

#         # Create a fresh report for this run.
#         report = CycleReport()

#         # Record the beginning of the agent's execution.
#         _record(report, "THINK", message="inventory cycle started")

#         # Step 1: ask the inventory tool to read the current stock snapshot.
#         _record(report, "ACT", tool="get_inventory_snapshot")

#         snap = self._call("get_inventory_snapshot")

#         # OBSERVE records whether the tool succeeded and any error code.
#         _record(
#             report,
#             "OBSERVE",
#             tool="get_inventory_snapshot",
#             ok=snap.ok,
#             error_code=snap.error_code,
#         )

#         # If inventory could not be read, the agent cannot continue.
#         # Record the failure and finish the cycle safely.
#         if not snap.ok:
#             report.errors.append(snap.error_code or "UNKNOWN")

#             _record(
#                 report,
#                 "DONE",
#                 alerts=0,
#                 drafts=0,
#                 errors=len(report.errors),
#             )
#             return report

#         # Process each product independently.
#         # A failure for one product should not automatically stop
#         # the agent from checking the remaining products.
#         for product in snap.data:
#             report.products_checked += 1

#             # Step 2: run deterministic stock analysis for this product.
#             _record(
#                 report,
#                 "ACT",
#                 tool="analyze_stock",
#                 product_id=product.product_id,
#             )

#             res = self._call("analyze_stock", product=product)

#             # Record whether the analysis tool succeeded.
#             _record(
#                 report,
#                 "OBSERVE",
#                 tool="analyze_stock",
#                 product_id=product.product_id,
#                 ok=res.ok,
#                 error_code=res.error_code,
#             )

#             # If analysis fails, skip this product and continue.
#             # The warning identifies which product could not be analyzed.
#             if not res.ok:
#                 report.skipped.append(
#                     f"{product.product_id}: {res.error_code}"
#                 )

#                 log.warning(
#                     "skipped product %s: %s",
#                     product.product_id,
#                     res.error_code,
#                 )
#                 continue

#             # The tool returned a successful StockAnalysis object.
#             analysis: StockAnalysis = res.data  # Store the successful stock analysis result in the analysis variable.

#             # A product with no severity is considered healthy.
#             # Record the analysis result and move to the next product.
#             if analysis.severity is None:
#                 _record(
#                     report,
#                     "ANALYZE",
#                     product_id=product.product_id,
#                     severity=None,
#                 )
#                 continue

#             # Record the important analysis values in the trace.
#             # These fields help explain why the product needs attention.
#             _record(
#                 report,
#                 "ANALYZE",
#                 product_id=product.product_id,
#                 severity=analysis.severity.value,
#                 available=analysis.available,
#                 reorder_point=analysis.reorder_point,
#             )

#             # Step 3: create an improved wording explanation with the LLM.
#             reason = write_reason(product, analysis, self._llm_call)

#             # Step 4: create an inventory alert for the product.
#             _record(
#                 report,
#                 "ACT",
#                 tool="create_alert",
#                 product_id=product.product_id,
#             )

#             alert = self._call(
#                 "create_alert",
#                 product=product,
#                 analysis=analysis,
#                 reason=reason,
#             )

#             # Record the alert creation result.
#             _record(
#                 report,
#                 "OBSERVE",
#                 tool="create_alert",
#                 product_id=product.product_id,
#                 ok=alert.ok,
#                 error_code=alert.error_code,
#             )

#             # Update the report based on the tool result.
#             if alert.ok:
#                 report.alerts_created += 1

#             elif alert.error_code == "DUPLICATE_ALERT":
#                 # A duplicate alert is expected on a later cycle.
#                 # It is skipped rather than treated as a system error.
#                 report.skipped.append(
#                     f"{product.product_id}: duplicate alert"
#                 )

#             else:
#                 # Any other alert failure is recorded as an error.
#                 report.errors.append(
#                     f"{product.product_id}: {alert.error_code}"
#                 )

#             # Step 5: request a purchase-order draft.
#             # The tool re-checks whether the severity, supplier,
#             # and suggested quantity allow a draft to be created.
#             _record(
#                 report,
#                 "ACT",
#                 tool="create_po_draft",
#                 product_id=product.product_id,
#             )

#             draft = self._call(
#                 "create_po_draft",
#                 product=product,
#                 analysis=analysis,
#                 reason=reason,
#             )

#             # Record the purchase-order draft result in the trace.
#             _record(
#                 report,
#                 "OBSERVE",
#                 tool="create_po_draft",
#                 product_id=product.product_id,
#                 ok=draft.ok,
#                 error_code=draft.error_code,
#             )

#             # Update the report based on the draft creation result.
#             if draft.ok:
#                 report.drafts_created += 1

#             elif draft.error_code == "DUPLICATE_DRAFT":
#                 # Prevent creating the same draft again on another cycle.
#                 report.skipped.append(
#                     f"{product.product_id}: duplicate draft"
#                 )

#             elif (
#                 draft.error_code
#                 and draft.error_code.startswith("DRAFT_NOT_ALLOWED:")
#             ):
#                 # This is an expected business-rule restriction,
#                 # for example low severity, missing supplier,
#                 # or a calculated quantity of zero.
#                 report.skipped.append(
#                     f"{product.product_id}: {draft.error_code}"
#                 )

#             else:
#                 # Unexpected draft failures are added to the error list.
#                 report.errors.append(
#                     f"{product.product_id}: {draft.error_code}"
#                 )

#         # Step 6: record the final totals in the trace.
#         # This event marks the end of the cycle and summarizes its result.
#         _record(
#             report,
#             "DONE",
#             checked=report.products_checked,
#             alerts=report.alerts_created,
#             drafts=report.drafts_created,
#             skipped=len(report.skipped),
#             errors=len(report.errors),
#         )

#         # Return the report so the caller can print it, test it,
#         # expose it through an API, or save it for the dashboard.
#         return report