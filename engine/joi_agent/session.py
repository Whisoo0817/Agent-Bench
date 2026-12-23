"""Public entry point for a conversation in a trusted space."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from spaces import PLUGINS

from .agent import TOOL, Conversation, local_chat
from .continuity import Continuity
from .environment import Environment
from .recovery import finish
from .related import Related


@dataclass(frozen=True, kw_only=True)
class Profile:
    """Reusable settings. Each build creates independent memory and document links."""

    system_prompt: str | None = None
    tool_description: str | None = None
    thinking: bool = True
    max_tokens: int = 4096
    budget: int = 16
    time_zone: str | None = None
    memory_factory: Callable[[], Continuity] | None = None
    links: Path | None = None
    recovery: Callable = finish


def build(space, *, profile=None, history=(), load=None, instructions=""):
    """Use the adapter's profile unless the host supplies a complete replacement."""
    adapter = PLUGINS[space]
    if profile is None:
        profile = getattr(adapter, "profile", Profile)()
    tool = TOOL
    if profile.tool_description is not None:
        tool = {
            **TOOL,
            "function": dict(TOOL["function"], description=profile.tool_description),
        }
    chat = partial(
        local_chat, thinking=profile.thinking, limit=profile.max_tokens, tool=tool
    )
    return Conversation(
        space,
        chat=chat,
        final_chat=local_chat,
        history=history,
        load=load,
        budget=profile.budget,
        time_zone=profile.time_zone,
        memory=profile.memory_factory() if profile.memory_factory else None,
        related=Related(Environment(adapter), profile.links, guidance=True)
        if profile.links
        else None,
        system_prompt=profile.system_prompt,
        instructions=instructions,
        recovery=profile.recovery,
    )
