"""
agent.py
========
ReAct Inventory Agent 

Guarantees:
    * The backend loads the snapshot and iterates every product.
    * A product is only "completed" when the stock analysis actually ran
      (directly, or inside a successful write tool).
    * A data issue recorded by check_inventory_data alone leaves the product "incomplete".
    * MAX_AGENT_STEPS counts tool rounds, not tool calls. Multiple tool
      calls in one llm response count as one round.
    * After the last tool round, one final llm call (without tools) is
      always allowed so the llm can summarise the last observation.
    * Actions recorded before a timeout are still included in the report.
    * The total timeout starts at the beginning of arun(), before the
      snapshot is loaded.

Concurrency:
    RunContext is mutable per run, so products are processed sequentially.
"""

# Postpone the evaluation of type annotations.
# This allows type hints to refer to classes that may be defined later
# in the module, without requiring those classes to exist immediately.
from __future__ import annotations

"""
The statement `from __future__ import annotations` postpones
the evaluation of type annotations.

Normally, Python evaluates type annotations when a function
or class is defined. This can cause a NameError if a type
is referenced before it has been defined.

Example without postponed annotations:

    class InventoryAgent:
        def get_report(self) -> CycleReport:
            ...

    class CycleReport:
        ...

Python may raise a NameError because CycleReport has not
been defined when get_report() is declared.

With `from __future__ import annotations`:
The annotation is stored in a postponed form, so Python
does not need to resolve CycleReport immediately.
"""

# Import asyncio for asynchronous execution, timeouts, and event-loop operations.
import asyncio

# Import json to parse JSON-formatted tool arguments and provider error responses.
import json

# Import logging to record warnings, errors, and diagnostic information.
import logging

# Import dataclass to define classes that primarily store structured data.
# Import asdict to convert a dataclass instance into a dictionary.
# Import field to create per-instance default values for mutable fields.
from dataclasses import asdict, dataclass, field

# Import date for the current business date.
# Import datetime and timezone to create timezone-aware timestamps.
from datetime import date, datetime, timezone

# Import Any for type annotations where the exact type is flexible.
from typing import Any

# Import LangChain message classes.
# SystemMessage carries instructions for the model.
# HumanMessage carries the task or input supplied to the model.
from langchain_core.messages import HumanMessage, SystemMessage

# Import the inventory agent configuration module.
# It contains settings such as the maximum number of agent steps and timeouts.
from . import inventory_agent_config as cfg

# Import the prompt module.
# It contains the system prompt builder, user prompt builder, and policies.
from . import prompts

# Import the interface used to access inventory data.
# The agent depends on this abstraction rather than a specific database implementation.
from ...services.inventory_service import InventoryDataPort

# Import RunContext, which stores per-run inventory data and action records.
# Import build_inventory_tools, which creates the tools available to the agent.
from .inventory_tools import RunContext, build_inventory_tools

# Create a logger dedicated to this inventory agent module.
# Other modules can configure logging for this named logger.
log = logging.getLogger("inventory_agent")


# Use a dataclass to define the structured report returned by an inventory review.
@dataclass
class ReviewReport:
    """Final result of one full inventory review."""

    # Overall status of the full review.
    # Possible values are completed, partial, timeout, or failed.
    status: str = "completed"          # completed / partial / timeout / failed

    # Number of products for which the agent attempted a review.
    products_attempted: int = 0

    # Number of products whose stock analysis was supported by evidence.
    # This is not simply the number of products the loop visited.
    products_checked: int = 0          # completed with evidence only

    # Number of alerts successfully created during this review.
    alerts_created: int = 0

    # Number of purchase-order drafts successfully created.
    drafts_created: int = 0

    # Store the detailed result for each product.
    # Each dictionary may contain product information, status, summary,
    # data issues, and actions recorded for that product.
    results: list[dict[str, Any]] = field(default_factory=list)

    # Store product-level failures and their details.
    failed: list[dict[str, Any]] = field(default_factory=list)

    # Store unresolved problems that affect the overall review.
    unresolved: list[str] = field(default_factory=list)

    # Store the final backend-generated summary of the full review.
    summary: str = ""

    # Store trace events that describe the execution history.
    trace: list[dict[str, Any]] = field(default_factory=list)

    # Store the UTC timestamp when the review started.
    started_at: str = ""

    # Store the UTC timestamp when the review finished.
    finished_at: str = ""

    # Define a method that converts the report into a dictionary.
    def to_dict(self) -> dict[str, Any]:
        """JSON-ready representation for the API layer."""

        # Convert all dataclass fields into a regular dictionary.
        # This makes the report easier to serialize and return from an API.
        return asdict(self)


# Define a helper function that returns the current UTC timestamp as text.
def _now() -> str:

    # Use timezone-aware UTC time and convert it to ISO 8601 format.
    # ISO format is convenient for API responses and logs.
    return datetime.now(timezone.utc).isoformat()


# Define a helper function for adding an event to the report trace.
def _trace(report: ReviewReport, step: str, **data: Any) -> None:

    # Append one trace dictionary.
    # The "step" field identifies the event, while **data adds event-specific details.
    report.trace.append({"step": step, **data})


# Build a compact text representation of one product's inventory information.
def _product_context(product: Any) -> str:
    """Compact facts injected into the prompt (no daily_sales array)."""

    # Join the product facts into one multiline string.
    # This text becomes part of the model's system prompt.
    return "\n".join([

        # Include the product's unique database identifier.
        f"product_id: {product.product_id}",

        # Include the product's SKU, which is commonly used for identification.
        f"sku: {product.sku}",

        # Include the product's display name.
        f"name: {product.name}",

        # Include the total quantity currently on hand.
        f"quantity_on_hand: {product.quantity_on_hand}",

        # Include the quantity reserved for orders or other commitments.
        f"quantity_reserved: {product.quantity_reserved}",

        # Calculate the quantity available for new demand.
        # This is on-hand stock minus reserved stock.
        f"available: {product.quantity_on_hand - product.quantity_reserved}",

        # Include the supplier identifier, if available.
        f"supplier_id: {product.supplier_id}",

        # Include the supplier's lead time in days.
        f"lead_time_days: {product.lead_time_days}",

        # Include the product's purchase pack size.
        f"pack_size: {product.pack_size}",

        # Include the number of days represented in the sales history.
        # The actual daily_sales values are intentionally not inserted here.
        f"sales_history_days: {len(product.daily_sales)}",
    ])


# Extract readable text from a message returned by the model.
def _content_text(message: Any) -> str:
    """Extract plain text from an AI message, safely."""

    # Read the message content.
    # getattr avoids an AttributeError if the object has no content attribute.
    content = getattr(message, "content", "")

    # If the content is already a string, remove surrounding whitespace.
    if isinstance(content, str):
        return content.strip()

    # Some model providers return content as a list of text or multimodal blocks.
    if isinstance(content, list):

        # Create a list to collect text from the content blocks.
        parts: list[str] = []

        # Process each block in the content list.
        for part in content:

            # If the block is a dictionary, try to extract its "text" field.
            if isinstance(part, dict):
                parts.append(str(part.get("text", "")))

            # Otherwise, convert the block itself to text.
            else:
                parts.append(str(part))

        # Join non-empty text blocks and remove surrounding whitespace.
        return " ".join(p for p in parts if p).strip()

    # For any other content type, convert it to text and trim whitespace.
    return str(content).strip()


# Convert an exception into a concise, readable error description.
def _describe_error(exc: BaseException) -> str:
    """Prefer the provider's error body over LangChain's 'Error code: 400'."""

    # Prefer the underlying exception if one exists.
    # This can expose the original provider error wrapped by another exception.
    cause = exc.__cause__ or exc

    # Try to retrieve the HTTP response attached to the exception.
    response = getattr(cause, "response", None)

    # Extract the response body as text, or use an empty string if unavailable.
    text = getattr(response, "text", "") or ""

    # If the provider returned a response body, inspect it.
    if text:

        # Attempt to parse the response body as JSON.
        try:
            data = json.loads(text)

        # If the body is not valid JSON, treat it as plain text.
        except json.JSONDecodeError:
            data = None

        # If the parsed response is a dictionary, extract its error details.
        if isinstance(data, dict):

            # Prefer the "error" field, then "message", then the full response.
            detail = data.get("error") or data.get("message") or data

            # Some APIs nest the actual message inside an error dictionary.
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("error") or detail

            # Convert the extracted error details to text.
            text = str(detail)

        # Return the exception class and a trimmed provider error message.
        # Limit the text to 300 characters to keep logs and reports concise.
        return f"{exc.__class__.__name__}: {text.strip()[:300]}"

    # If no response body is available, return only the exception class name.
    return exc.__class__.__name__


# Create a safe copy of tool arguments for tracing.
def _safe_args(args: Any) -> dict[str, Any]:
    """Trace-safe copy of tool arguments."""

    # Only dictionaries are accepted as structured tool arguments.
    if not isinstance(args, dict):
        return {}

    # Create a new dictionary so the original arguments are not modified.
    safe: dict[str, Any] = {}

    # Process each argument separately.
    for key, value in args.items():

        # Limit the length of the "reason" field if it is a string.
        # This keeps trace output from becoming excessively large.
        if key == "reason" and isinstance(value, str):
            safe[key] = value[:200]

        # Preserve all other argument values as they are.
        else:
            safe[key] = value

    # Return the sanitized argument dictionary.
    return safe


# Reduce a full tool observation to a short trace-friendly representation.
def _brief(observation: dict[str, Any]) -> dict[str, Any]:
    """Short, human-readable tool result for the trace."""

    # If the tool failed, record its error code only.
    if not observation.get("ok"):
        return {"error_code": observation.get("error_code")}

    # Extract the stock analysis result, if present.
    analysis = observation.get("analysis")

    # If the analysis is a dictionary, keep only key summary fields.
    if isinstance(analysis, dict):
        return {
            "severity": analysis.get("severity"),
            "available": analysis.get("available"),
        }

    # If the observation contains an alert identifier, return it.
    if "alert_id" in observation:
        return {"alert_id": observation["alert_id"]}

    # If the observation contains a purchase-order identifier, return it.
    if "purchase_order_id" in observation:
        return {"purchase_order_id": observation["purchase_order_id"]}

    # If the observation contains data validation issues, summarize them.
    if "issues" in observation:
        return {
            "is_clean": observation.get("is_clean"),
            "issues": observation.get("issues"),
        }

    # If the observation contains sales trend information, summarize it.
    if "direction" in observation:
        return {
            "direction": observation.get("direction"),
            "change_percent": observation.get("change_percent"),
        }

    # Return an empty dictionary if no recognized summary fields exist.
    return {}


# Determine whether a successful tool observation counts as stock-review evidence.
def _is_evidence(tool_name: str, observation: dict[str, Any]) -> bool:
    """A product counts as reviewed only when the analysis actually ran.

    The write tools recompute the analysis internally, so a successful write
    is evidence too. A bare check_inventory_data observation is not: it
    records a data problem, it does not review the stock.
    """

    # A failed tool call cannot provide successful review evidence.
    if not observation.get("ok"):
        return False

    # These tools either run stock analysis directly or perform a write
    # operation that internally recomputes the stock analysis.
    # A successful check_inventory_data call alone does not count as evidence.
    return tool_name in {"analyze_stock", "create_alert", "create_po_draft"}


# Construct the overall review summary using backend report data.
def _build_summary(report: ReviewReport) -> str:
    """Counts come from the backend; the LLM only contributes per-product text."""

    # Start with counts maintained by the backend.
    # These values are not trusted from model-generated text.
    lines = [
        f"Reviewed {report.products_checked}/{report.products_attempted} product(s): "
        f"{report.alerts_created} alert(s), {report.drafts_created} PO draft(s)."
    ]

    # Add a short summary for each product that has summary text.
    for item in report.results:

        # Retrieve the product summary and remove surrounding whitespace.
        summary = (item.get("summary") or "").strip()

        # Only include a summary when it is non-empty.
        if summary:
            lines.append(
                # Prefer the SKU as the product label.
                # If the SKU is missing, use the product ID instead.
                f"- {item.get('sku', item.get('product_id'))}: {summary}"
            )

    # Add unresolved issues, if any.
    if report.unresolved:
        lines.append("Unresolved: " + "; ".join(report.unresolved))

    # Limit the summary length to avoid producing an overly long response.
    if len(lines) > 25:

        # Keep the first 25 lines and add an ellipsis marker.
        lines = lines[:25] + ["..."]

    # Return the summary as a multiline string.
    return "\n".join(lines)


# Execute one tool requested by the model and return a structured observation.
async def _execute_tool(tools_by_name: dict[str, Any],
                        call: dict[str, Any]) -> dict[str, Any]:
    """Run one requested tool and always return a JSON-safe observation."""

    # Extract the tool name from the model's tool-call dictionary.
    name = call.get("name")

    # Validate that the tool name is a non-empty string.
    if not isinstance(name, str) or not name:
        return {"ok": False, "error_code": "INVALID_TOOL_CALL"}

    # Extract the raw arguments supplied with the tool call.
    raw_args = call.get("args")

    # If no arguments were supplied, use an empty dictionary.
    if raw_args is None:
        args: dict[str, Any] = {}

    # If arguments are already a dictionary, use them directly.
    elif isinstance(raw_args, dict):
        args = raw_args

    # If arguments are supplied as a JSON string, parse them.
    elif isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)

        # Return an error observation if the JSON cannot be parsed.
        except json.JSONDecodeError:
            return {"ok": False, "error_code": "INVALID_ARGUMENTS"}

        # Tool arguments must be a dictionary after parsing.
        if not isinstance(parsed, dict):
            return {"ok": False, "error_code": "INVALID_ARGUMENTS"}

        # Store the validated parsed arguments.
        args = parsed

    # Reject all other argument types.
    else:
        return {"ok": False, "error_code": "INVALID_ARGUMENTS"}

    # ---------------- TOOL DISPATCH ----------------
    # This line performs the dispatch operation.
    # The model provides a tool name, and this dictionary lookup finds
    # the corresponding tool object that can execute that name.
    # The dictionary is created earlier in arun() as tools_by_name.
    # This is not the tool registry creation itself; it is the lookup
    # used to dispatch the selected tool to its implementation.
    tool = tools_by_name.get(name)

    # If the requested name is not present in the available tool dictionary,
    # the model requested a tool that is not allowed or does not exist.
    if tool is None:

        # Record a warning for debugging purposes.
        log.warning("model requested unknown tool %r", name)

        # Return a safe error observation instead of executing anything.
        return {"ok": False, "error_code": "TOOL_NOT_ALLOWED"}

    # Attempt to execute the selected tool.
    try:

        # Call the tool asynchronously with the validated arguments.
        # ainvoke() is LangChain's asynchronous invocation method.
        # The tool's implementation performs the actual operation.
        result = await tool.ainvoke(args)

    # Catch tool execution errors so one tool failure does not directly
    # crash this helper or the entire inventory review.
    except Exception:

        # Write the full exception details to the application log.
        log.exception("tool %s failed", name)

        # Return a standardized failure observation to the agent.
        return {"ok": False, "error_code": "TOOL_FAILED"}

    # If the tool already returned a dictionary, pass it through.
    # Otherwise, wrap the result in a consistent dictionary structure.
    return result if isinstance(result, dict) else {"ok": True, "data": result}


# Define the main runner that connects inventory data, tools, and the model.
class InventoryRunner:
    """Wires tools + LLM and runs one full review."""

    # Initialize the runner with the data interface, model, and date provider.
    def __init__(self, port: InventoryDataPort, model: Any, today_fn=date.today):

        # Store the inventory data port for use during the review.
        self._port = port

        # Store the configured language model instance.
        self._model = model

        # Store the function used to obtain today's date.
        # This can be replaced in tests to provide a deterministic date.
        self._today = today_fn

    # -- sync entry point (APScheduler / worker threads) -------------------
    # Provide a synchronous method for schedulers or worker threads.
    def run(self) -> ReviewReport:

        # Check whether this thread already has a running event loop.
        try:
            asyncio.get_running_loop()

        # If there is no running event loop, asyncio.run() can create one.
        except RuntimeError:
            return asyncio.run(self.arun())

        # If an event loop is already running, do not start another one.
        # Async callers should use await runner.arun() instead.
        raise RuntimeError(
            "InventoryRunner.run() cannot be called inside a running event loop. "
            "Use 'await runner.arun(...)' from an async endpoint instead."
        )

    # -- one product: bounded ReAct loop ----------------------------------
    # Review one product using the agent's bounded tool-calling loop.
    async def _review_product(
        self,
        model: Any,
        final_model: Any,
        tools_by_name: dict[str, Any],
        product: Any,
        report: ReviewReport,
    ) -> tuple[str, str, str | None, list[str]]:
        """Return (summary, status, error_code, data_issues).

        status is "completed" only when the stock analysis actually ran
        (directly, or inside a successful write tool).
        """

        # Import the graph builder inside the function.
        # Lazy importing can prevent circular-import problems between modules.
        from .graph import build_review_graph  # lazy: avoids circular import

        # Prepare the messages that will be supplied to the LLM.
        # This confirms that the model does receive an input even though
        # no customer chat message is involved in the inventory review.
        messages: list[Any] = [

            # The SystemMessage contains the agent's role, policies,
            # product facts, and instructions for using inventory tools.
            SystemMessage(
                content=prompts.build_product_system_prompt(

                    # Pass the inventory policies into the system prompt builder.
                    prompts.INVENTORY_AGENT_POLICIES,

                    # Pass compact facts about the current product.
                    _product_context(product),
                )
            ),

            # The HumanMessage contains the task for reviewing this product.
            # This is an internal task message, not necessarily a message
            # written by an end customer.
            HumanMessage(content=prompts.build_product_user_prompt(product)),
        ]

        # Construct the LangGraph workflow for this product.
        graph = build_review_graph(

            # Pass the shared report so the graph can append trace information.
            report=report,

            # Pass the product currently being reviewed.
            product=product,

            # Pass the tool dictionary used for name-based tool dispatch.
            tools_by_name=tools_by_name,

            # Pass the model configured with tools for agentic tool selection.
            model=model,

            # Pass the model without tools for the final summary call.
            final_model=final_model,

            # Pass the maximum number of tool rounds allowed.
            max_steps=cfg.MAX_AGENT_STEPS,
        )

        # Execute the graph asynchronously with its initial state.
        final = await graph.ainvoke(

            # Initial graph state for this product review.
            {
                # The model receives these messages as its conversation context.
                "messages": messages,

                # Start the tool-round counter at zero.
                "rounds": 0,

                # No stock-review evidence has been gathered yet.
                "reviewed": False,

                # No data issues have been recorded yet.
                "data_issues": [],

                # The agent has not produced a summary yet.
                "summary": "",

                # The step limit has not been exhausted at the start.
                "exhausted": False,
            },

            # Configure LangGraph's recursion safety limit.
            # This is a fallback safety net; the actual tool budget
            # is enforced by the graph's after_tools routing logic.
            config={"recursion_limit": 2 * cfg.MAX_AGENT_STEPS + 10},
        )

        # Extract the final summary from the graph state.
        summary = final["summary"]

        # Remove duplicate data issues while preserving their order.
        data_issues = list(dict.fromkeys(final["data_issues"]))

        # If the graph gathered sufficient evidence, mark the product complete.
        if final["reviewed"]:
            return (summary or "Review completed.", "completed", None, data_issues)

        # Determine why the product review did not complete.
        error = (
            # A data issue takes precedence when data problems were found.
            "DATA_ISSUE" if data_issues

            # Otherwise, report that the tool-step limit was reached.
            else "MAX_STEPS" if final["exhausted"]

            # If neither condition applies, no valid review evidence was gathered.
            else "NO_EVIDENCE"
        )

        # Return an incomplete result with the selected error code.
        return (summary or "No evidence gathered.", "incomplete", error, data_issues)


    # -- async entry point (FastAPI) --------------------------------------
    # This is the main asynchronous entry point for running the full review.
    async def _review_product_rules(
        self,
        tools_by_name: dict[str, Any],
        product: Any,
        report: ReviewReport,
    ) -> tuple[str, str, str | None, list[str]]:
        """Deterministic review used when no LLM is configured.

        Runs the same tools the LLM would use, in a fixed order:
        analyze_stock -> create_alert -> create_po_draft. The tools keep every
        business rule (severity, duplicates, supplier checks), so the result
        matches what the agent is allowed to do; only the reasoning is fixed.
        """
        product_id = product.product_id
        analysis = await asyncio.to_thread(
            tools_by_name["analyze_stock"].invoke, {"product_id": product_id})
        _trace(report, "RULES_ANALYZE", product_id=product_id,
               observation=_brief(analysis))
        if not analysis.get("ok"):
            return ("", "failed", analysis.get("error_code"),
                    [analysis.get("error_code") or "ANALYSIS_FAILED"])

        severity = analysis["analysis"].get("severity")
        if severity is None:
            return ("Stock is healthy; no action needed.", "completed", None, [])

        steps = []
        for name in ("create_alert", "create_po_draft"):
            result = await asyncio.to_thread(
                tools_by_name[name].invoke, {"product_id": product_id})
            _trace(report, "RULES_" + name.upper(), product_id=product_id,
                   observation=_brief(result))
            steps.append(f"{name}: {'ok' if result.get('ok') else result.get('error_code')}")
        return (f"Severity {severity}. " + "; ".join(steps) + ".", "completed", None, [])

    async def arun(self) -> ReviewReport:

        # Get the currently running event loop.
        loop = asyncio.get_running_loop()

        # Establish the total deadline at the beginning of arun().
        # Snapshot loading and all product reviews share this same time budget.
        deadline = loop.time() + cfg.TOTAL_TIMEOUT_SECONDS

        # Create a new report and record the review start time.
        report = ReviewReport(started_at=_now())

        # Create one mutable context for this review run.
        # It loads the snapshot and stores actions and counters.
        ctx = RunContext(self._port, self._today())

        # 0) Snapshot timeout is part of the total budget.
        # Calculate how much time remains before the total deadline.
        remaining = deadline - loop.time()

        # If the total budget has already expired, stop immediately.
        if remaining <= 0:

            # Mark the review as timed out.
            report.status = "timeout"

            # Record the reason the review could not proceed.
            report.unresolved.append("TOTAL_TIMEOUT_REACHED")

            # Build a summary from the report's current backend data.
            report.summary = _build_summary(report)

            # Record the finish timestamp.
            report.finished_at = _now()

            # Add a final trace event.
            _trace(report, "DONE", status=report.status)

            # Return the report without loading the snapshot.
            return report

        # Load the inventory snapshot with the remaining time budget.
        try:
            snapshot = await asyncio.wait_for(

                # Run the synchronous snapshot-loading method in a worker thread.
                # asyncio.to_thread prevents blocking the event loop.
                asyncio.to_thread(ctx.load_snapshot),

                # Limit snapshot loading to the remaining total time.
                timeout=remaining,
            )

        # Handle a timeout while loading the snapshot.
        except asyncio.TimeoutError:

            # Mark the review as timed out.
            report.status = "timeout"

            # Record the snapshot-specific timeout.
            report.unresolved.append("SNAPSHOT_TIMEOUT")

            # Generate the summary and finish timestamp.
            report.summary = _build_summary(report)
            report.finished_at = _now()

            # Record the final trace event and return.
            _trace(report, "DONE", status=report.status)
            return report

        # Handle any other exception raised while loading the snapshot.
        except Exception:

            # Log the exception traceback.
            log.exception("snapshot failed")

            # Mark the review as failed.
            report.status = "failed"

            # Record that the snapshot could not be obtained.
            report.unresolved.append("SNAPSHOT_UNAVAILABLE")

            # Generate the summary and finish timestamp.
            report.summary = _build_summary(report)
            report.finished_at = _now()

            # Record the final trace event and return.
            _trace(report, "DONE", status=report.status)
            return report

        # Record whether the snapshot loaded successfully.
        # Include its error code if the snapshot operation failed.
        _trace(report, "SNAPSHOT", ok=snapshot.ok, error_code=snapshot.error_code)

        # Stop if the snapshot reports a failure.
        if not snapshot.ok:

            # Mark the full review as failed.
            report.status = "failed"

            # Use the snapshot's error code, or a fallback code.
            report.unresolved.append(snapshot.error_code or "SNAPSHOT_UNAVAILABLE")

            # Generate the summary and finish timestamp.
            report.summary = _build_summary(report)
            report.finished_at = _now()

            # Record the final trace event and return.
            _trace(report, "DONE", status=report.status)
            return report

        # 1) Bind tools ONCE, on the SAME ctx that loaded the snapshot.
        # Create the inventory tools using the context that owns this run's data.
        tools = build_inventory_tools(ctx)

        # ---------------- TOOL REGISTRY ----------------
        # This dictionary is the tool registry used by this agent.
        # Each key is a tool's name, and each value is the corresponding
        # LangChain tool object that knows how to execute that tool.
        # The registry allows the agent to find a tool by name instead
        # of using a long sequence of hard-coded if/else statements.
        # This line registers the available tools for name-based lookup.
        tools_by_name = {tool.name: tool for tool in tools}

        # Bind the available tools to the language model.
        # This enables the model to return tool-call requests for these tools.
        # Binding tools does not execute them; it makes them available
        # for the model to choose from during its reasoning/tool-selection loop.
        # No model (no API key): fall back to the deterministic rules path.
        model = self._model.bind_tools(tools) if self._model is not None else None

        # Keep the original model without tool binding.
        # This model is used for the final call that summarizes observations
        # without requesting additional tools.
        final_model = self._model

        # Get all products from the loaded snapshot.
        # The backend, not the LLM, controls which products are reviewed.
        products = list(ctx.products.values())

        # Track whether the full run exceeded its total time budget.
        timed_out = False

        # 2) Deterministic iteration: every snapshot product gets a review.
        # The outer loop is controlled by the backend.
        # The LLM dynamically chooses tools inside each product review,
        # but it does not decide which products are included in this loop.
        for product in products:

            # Calculate the remaining total time before starting this product.
            remaining = deadline - loop.time()

            # If the total deadline has passed, stop processing more products.
            if remaining <= 0:

                # Remember that the overall run timed out.
                timed_out = True

                # Record the timeout as an unresolved issue.
                report.unresolved.append("TOTAL_TIMEOUT_REACHED")

                # Add a timeout trace event.
                _trace(report, "TOTAL_TIMEOUT")

                # Exit the product loop.
                break

            # Increment the number of products the backend attempted to review.
            report.products_attempted += 1

            # Record the current length of the action list.
            # This allows the report to include only actions created
            # during the review of the current product.
            action_start = len(ctx.actions)

            # Record that the review of this product has started.
            _trace(report, "PRODUCT_START", product_id=product.product_id)

            # Initialize the product's summary as empty.
            summary = ""

            # Assume failure until the review returns a successful status.
            product_status = "failed"

            # Initialize the product-level error code.
            product_error: str | None = None

            # Initialize the detailed error text.
            product_detail: str | None = None

            # Initialize the list of data issues found for this product.
            data_issues: list[str] = []

            # Execute the product review with a product-level timeout.
            try:
                (summary, product_status, product_error,
                 data_issues) = await asyncio.wait_for(

                    # Run the agentic review for this product.
                    self._review_product(
                        model,
                        final_model,
                        tools_by_name,
                        product,
                        report,
                    ) if model is not None else self._review_product_rules(
                        tools_by_name,
                        product,
                        report,
                    ),

                    # Use the smaller of the per-product timeout
                    # and the remaining total-run time.
                    timeout=min(cfg.AGENT_TIMEOUT_SECONDS, remaining),
                )

            # Handle a timeout during the product review.
            except asyncio.TimeoutError:

                # Mark this product as timed out.
                product_status = "timeout"

                # Set a standard timeout error code.
                product_error = "TIMEOUT"

                # Store a concise timeout detail.
                product_detail = "TIMEOUT"

            # Handle unexpected errors during the product review.
            except Exception as exc:

                # Mark this product as failed.
                product_status = "failed"

                # Use the exception class as the product error code.
                product_error = exc.__class__.__name__

                # Extract a more useful error description.
                product_detail = _describe_error(exc)

                # Log the product ID and the error detail.
                log.error("product %s failed: %s",
                          product.product_id, product_detail)

                # Log the traceback at debug level.
                log.debug("product %s traceback", product.product_id,
                          exc_info=True)

            # This finally block runs whether the review succeeds,
            # fails, or times out.
            finally:

                # Collect the actions created since this product started.
                # Actions recorded before a timeout are therefore preserved.
                actions = ctx.actions[action_start:]

            # If the product review completed with evidence, increment
            # the backend's completed-product counter.
            if product_status == "completed":
                report.products_checked += 1

            # Otherwise, record the product as failed or incomplete.
            else:

                # Prefer detailed error text, then error code,
                # then a generic incomplete marker.
                detail = product_detail or product_error or "INCOMPLETE"

                # Append the failure information to the report.
                report.failed.append({
                    "product_id": product.product_id,
                    "error_code": product_error or "INCOMPLETE",
                    "detail": detail,
                })

                # Add a readable unresolved issue for this product.
                report.unresolved.append(
                    f"{product.product_id}: {detail}"
                )

            # Add each data issue to the report's unresolved list.
            for issue in data_issues:
                report.unresolved.append(
                    f"{product.product_id}: data_issue:{issue}"
                )

            # Store the complete product-level result.
            report.results.append({
                "product_id": product.product_id,
                "sku": product.sku,
                "status": product_status,
                "summary": summary,
                "data_issues": data_issues,
                "actions": actions,
            })

            # Record the end of this product's review in the trace.
            _trace(
                report,
                "PRODUCT_DONE",
                product_id=product.product_id,
                status=product_status,
                actions=len(actions),
                data_issues=data_issues,
            )

        # 3) Counts and status come from backend state, not LLM text.
        # Copy the actual alert counter from the run context.
        report.alerts_created = ctx.alerts_created

        # Copy the actual purchase-order draft counter from the run context.
        report.drafts_created = ctx.drafts_created

        # Determine the overall status of the full inventory review.
        if timed_out:

            # A total-run timeout takes precedence over other statuses.
            report.status = "timeout"

        # If every attempted product failed, mark the run as failed.
        elif report.failed and len(report.failed) == report.products_attempted:
            report.status = "failed"

        # If there are some failures or unresolved issues,
        # the run completed only partially.
        elif report.failed or report.unresolved:
            report.status = "partial"

        # If no failures or unresolved issues remain, the review completed.
        else:
            report.status = "completed"

        # Build the final summary from backend-maintained counts
        # and the per-product summaries returned by the agent.
        report.summary = _build_summary(report)

        # Record the full review's finish timestamp.
        report.finished_at = _now()

        # Append the final trace event with the main run statistics.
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

        # Return the completed report to the caller.
        return report