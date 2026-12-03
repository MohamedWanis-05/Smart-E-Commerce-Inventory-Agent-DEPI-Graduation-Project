"""
inventory_agent_config.py
=========================
Execution limits for the ReAct inventory agent.

MAX_AGENT_STEPS        maximum tool rounds for ONE product.
                       Multiple tool calls in one model response count as
                       one round. After the last round, one final model
                       call (without tools) is always allowed.
AGENT_TIMEOUT_SECONDS  hard timeout for ONE product.
TOTAL_TIMEOUT_SECONDS  hard timeout for the WHOLE review. It starts before
                       the snapshot is loaded.
"""

MAX_AGENT_STEPS = 8
AGENT_TIMEOUT_SECONDS = 90
TOTAL_TIMEOUT_SECONDS = 10 * 90          # 10 minutes for the whole run