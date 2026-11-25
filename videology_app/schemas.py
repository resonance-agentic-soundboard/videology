from typing import List, Optional
from pydantic import BaseModel, Field


class ProbeRequest(BaseModel):
    url: str


class ExtractRequest(BaseModel):
    url: str
    soundId: Optional[str] = None
    title: Optional[str] = ""
    category: Optional[str] = "General"
    tags: Optional[List[str]] = Field(default_factory=list)
    desc: Optional[str] = ""
    startSec: Optional[float] = None
    endSec: Optional[float] = None
    sourceTime: Optional[str] = None
    format: Optional[str] = "mp3"
    bitrate: Optional[str] = "128k"
    resolution: Optional[str] = "720p"
    fullDuration: Optional[bool] = False
    retainVideo: Optional[bool] = False


class ConfigUpdateRequest(BaseModel):
    max_clip_duration_sec: Optional[float] = None
    default_bitrate: Optional[str] = None
    default_format: Optional[str] = None
