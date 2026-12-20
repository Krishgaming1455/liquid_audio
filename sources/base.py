from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

@dataclass
class ResolvedSource:
    provider: str
    priority: int  # 1: Local, 2: Self-hosted, 3: Pluggable Hi-Res, 4: Stream Fallback
    uri: str       # local file path or stream URL
    codec: str     # flac, alac, wav, opus, aac
    is_lossless: bool
    title: str
    artist: str
    album: str
    duration: float
    cover_url: Optional[str] = None
    extra_meta: Optional[Dict[str, Any]] = None

class BaseAudioProvider(ABC):
    name: str = "Base"
    priority: int = 99

    @abstractmethod
    def is_available(self) -> bool:
        pass

    @abstractmethod
    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        pass

    @abstractmethod
    def search(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        pass
