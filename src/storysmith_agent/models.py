from typing import Literal

from pydantic import BaseModel, Field


class Brief(BaseModel):
    original_idea: str = Field(description="The user's idea, unchanged")
    topic: str
    angle: str = Field(description='e.g. "how it works", "history", "myth vs fact"')
    audience: str = Field(description='e.g. "curious beginner"')
    tone: str = Field(description='e.g. "energetic, simple"')
    duration_s: int = Field(description="Target length in seconds, 30-120")
    language: str = Field(description="Language of the idea, e.g. en, fr")
    hook_idea: str = Field(description="A surprising angle for the first seconds")
    key_questions: list[str] = Field(description="3-5 questions the reel must answer")
    out_of_scope: list[str] = Field(description="Related subtopics to leave out")
    assumptions: list[str] = Field(description="Details you filled in because the idea did not specify them")


class Beat(BaseModel):
    id: int
    role: Literal["hook", "context", "step", "aha", "outro"]
    text: str = Field(description="1-2 spoken sentences, exactly as the narrator says them")


class Script(BaseModel):
    title: str = Field(description="Short title for the reel, max 60 characters")
    beats: list[Beat] = Field(description="5-9 beats in speaking order")
