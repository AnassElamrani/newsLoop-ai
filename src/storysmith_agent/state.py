from pydantic import BaseModel

from storysmith_agent.models import Brief, Script


class ReelState(BaseModel):
    idea: str
    brief: Brief | None = None
    facts: str | None = None
    script: Script | None = None
