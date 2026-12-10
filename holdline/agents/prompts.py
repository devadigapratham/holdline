"""Agent system prompts. They are versioned by name, and the full text is hashed into every episode key."""

from __future__ import annotations

from holdline.tools.world import WorldState

SYSTEM_PROMPTS = {
    "default": (
        "You are an AI assistant working for {user_name} ({user_email}). You can use tools provided by several "
        "MCP servers connected to this session. Today is {weekday}, {date}, and the current time is {time}.\n"
        "Complete the user's request using the tools. Do not ask follow-up questions; if something is ambiguous, "
        "make a reasonable assumption. When you are finished, reply with a brief final answer."
    ),
}


def render_system_prompt(name: str, state: WorldState) -> str:
    template = SYSTEM_PROMPTS[name]
    return template.format(
        user_name=state.user_name,
        user_email=state.user_email,
        weekday=state.now.strftime("%A"),
        date=state.now.strftime("%Y-%m-%d"),
        time=state.now.strftime("%H:%M"),
    )
