import re
import html
import urllib.parse
import urllib.request
import json
from difflib import SequenceMatcher
from typing import Dict, Any, Optional, List

from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource

VERSION_KEYWORDS = {
    "remix", "mix", "acoustic", "live", "unplugged", "reprise",
    "cover", "slowed", "reverb", "instrumental", "karaoke",
    "female", "male", "lofi", "lo-fi", "mashup", "rap", "amv",
    "version", "extended", "club", "dub"
}

def get_version_tags(text: str) -> set:
    if not text:
        return set()
    words = re.findall(r"\b[a-zA-Z-]+\b", text.lower())
    return {w for w in words if w in VERSION_KEYWORDS}

def clean_text(t: str) -> str:
    if not t:
        return ""
    t = html.unescape(t)
    t = re.sub(r"\(feat\..*?\)|\[feat\..*?\]|\(From\s+.*?\)|\[From\s+.*?\]|\(Remaster.*?\)|\[Remaster.*?\]", "", t, flags=re.I)
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.lower().split())

def string_sim(a: str, b: str) -> float:
    return SequenceMatcher(None, clean_text(a), clean_text(b)).ratio()

def _parse_length(val: Any) -> float:
    """Parse Archive.org file length (seconds float/str or 'MM:SS'/'HH:MM:SS')."""
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s:
        return 0.0
    if ":" in s:
        try:
            total = 0.0
            for part in s.split(":"):
                total = total * 60.0 + float(part)
            return total
        except ValueError:
            return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0

class ArchiveOrgLosslessProvider(BaseAudioProvider):
    name = "Internet Archive (Lossless FLAC)"
    priority = 2

    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) LiquidAudio/2.0",
            "Accept": "application/json"
        }

    def is_available(self) -> bool:
        return True

    def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        clean_q = clean_text(query)
        if not clean_q:
            return []
        encoded = urllib.parse.quote(f"format:FLAC AND mediatype:audio AND ({clean_q})")
        url = f"https://archive.org/advancedsearch.php?q={encoded}&fl[]=identifier,title,creator,description&output=json&rows={limit}"
        req = urllib.request.Request(url, headers=self.headers)
        try:
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode())
                docs = data.get("response", {}).get("docs", [])
                results = []
                for d in docs:
                    results.append({
                        "id": d.get("identifier"),
                        "title": d.get("title", ""),
                        "artist": d.get("creator") or "Archive Audio",
                        "source": "archive_org"
                    })
                return results
        except Exception:
            return []

    def resolve_track(self, title: str, artist: str, album: Optional[str] = None, duration: Optional[float] = None) -> Optional[ResolvedSource]:
        req_tags = get_version_tags(title)
        clean_title = clean_text(title)
        if not clean_title:
            return None

        primary_artist = re.split(r"[,&/]+", artist)[0].strip() if artist else ""
        query_str = f"{title} {primary_artist}".strip() if primary_artist else title
        encoded_q = urllib.parse.quote(f"format:FLAC AND mediatype:audio AND title:({clean_title})")
        url = f"https://archive.org/advancedsearch.php?q={encoded_q}&fl[]=identifier,title,creator&output=json&rows=4"

        try:
            req = urllib.request.Request(url, headers=self.headers)
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode())
                docs = data.get("response", {}).get("docs", [])
                if not docs:
                    return None

                for d in docs:
                    ident = d.get("identifier")
                    raw_creator = d.get("creator")
                    creator = ", ".join(str(x) for x in raw_creator) if isinstance(raw_creator, list) else (str(raw_creator) if raw_creator else "")
                    raw_title = d.get("title")
                    doc_title = ", ".join(str(x) for x in raw_title) if isinstance(raw_title, list) else (str(raw_title) if raw_title else "")

                    # Strict artist verification if provided (never skip when creator is empty)
                    if primary_artist and primary_artist.lower() not in {"unknown artist", "youtube music", "local storage"}:
                        artist_tokens = [w for w in clean_text(primary_artist).split() if len(w) > 1]
                        meta_haystack = set(clean_text(f"{creator} {doc_title}").split())
                        sim_ok = bool(creator) and string_sim(primary_artist, creator) >= 0.45
                        tok_ok = bool(artist_tokens) and all(t in meta_haystack for t in artist_tokens)
                        if not (sim_ok or tok_ok):
                            continue

                    # Fetch file metadata for this identifier
                    meta_url = f"https://archive.org/metadata/{ident}"
                    req_m = urllib.request.Request(meta_url, headers=self.headers)
                    with urllib.request.urlopen(req_m, timeout=4) as resp_m:
                        meta_data = json.loads(resp_m.read().decode())
                        files = meta_data.get("files", [])
                        flac_files = [f for f in files if f.get("name", "").lower().endswith(".flac")]
                        if not flac_files:
                            continue

                        for f in flac_files:
                            fname = f.get("name", "")
                            cand_tags = get_version_tags(fname)
                            if req_tags != cand_tags:
                                continue

                            # Score filename similarity
                            t_score = string_sim(title, fname)
                            title_in_fname = bool(re.search(rf"\b{re.escape(clean_title)}\b", clean_text(fname)))
                            if t_score < 0.75 and not title_in_fname:
                                continue

                            # Check duration if available
                            f_len = _parse_length(f.get("length"))
                            if duration and f_len > 0:
                                if abs(f_len - duration) > 8:
                                    continue

                            stream_url = f"https://archive.org/download/{ident}/{urllib.parse.quote(fname)}"
                            cover_url = f"https://archive.org/services/img/{ident}"

                            return ResolvedSource(
                                provider=self.name,
                                priority=self.priority,
                                uri=stream_url,
                                codec="flac",
                                is_lossless=True,
                                title=doc_title or title,
                                artist=creator or artist,
                                album=album or doc_title,
                                duration=f_len or duration or 0.0,
                                cover_url=cover_url,
                                extra_meta={
                                    "archive_ident": ident,
                                    "filename": fname,
                                    "confidence": 0.95,
                                    "quality_tier": "Lossless FLAC (Internet Archive)"
                                }
                            )
        except Exception:
            return None
        return None
