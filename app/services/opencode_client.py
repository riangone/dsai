"""Direct CLI interface to opencode for AI calls."""
from __future__ import annotations

import asyncio
import json
import logging
import shlex

logger = logging.getLogger(__name__)

MODEL_ID = "big-pickle"
PROVIDER_ID = "opencode"


async def call(
    message: str,
    session_id: str | None = None,
    continue_session: bool = False,
    tools: list[dict] | None = None,
) -> dict:
    """
    Call opencode CLI and return response.
    
    Args:
        message: The message to send (as CLI argument)
        session_id: opencode session ID
        continue_session: Whether to continue existing session
        tools: Tool definitions to include in message
        
    Returns:
        dict with 'text' (extracted text) and 'raw' (raw events)
    """
    cmd = ["opencode", "run", "--model", f"{PROVIDER_ID}/{MODEL_ID}", "--format", "json"]

    if session_id:
        cmd.extend(["--session", session_id])
    if continue_session:
        cmd.append("--continue")

    # Build full message with tools if provided
    full_message = message
    if tools:
        full_message += f"\n\nAVAILABLE_TOOLS: {json.dumps(tools, ensure_ascii=False)}"
        full_message += '\n\nIMPORTANT: If you need to use a tool, output a JSON object with \'tool_calls\' key.'

    # Add message as CLI argument
    cmd.append(full_message)

    try:
        logger.info("Calling opencode: %s ...", shlex.join(cmd[:6]))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=90.0,
        )

        if proc.returncode != 0:
            err = stderr.decode()
            logger.error("opencode CLI error (exit %d): %s", proc.returncode, err)
            raise RuntimeError(f"opencode CLI failed: {err}")

        # Parse JSON lines from output
        output = stdout.decode()
        err_output = stderr.decode()

        if err_output:
            logger.debug("opencode stderr: %s", err_output[:500])

        logger.debug("opencode stdout length: %d", len(output))
        logger.debug("opencode stdout preview: %s", output[:200])

        text_parts = []
        raw_events = []

        for line in output.strip().split('\n'):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                raw_events.append(event)
                if event.get("type") == "text" and "part" in event:
                    text = event["part"].get("text", "")
                    if text:
                        text_parts.append(text)
            except json.JSONDecodeError:
                pass

        full_text = ''.join(text_parts)
        logger.debug("Extracted text: %r", full_text[:200])
        return {"text": full_text, "raw": raw_events}

    except asyncio.TimeoutError:
        logger.error("opencode CLI timed out")
        raise RuntimeError("opencode CLI timed out")
    except Exception as exc:
        logger.error("opencode CLI error: %s", exc)
        raise
