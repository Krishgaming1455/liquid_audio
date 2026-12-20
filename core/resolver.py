import os
import re
import time
import threading
from typing import Dict, Any, Optional, List, Tuple
from liquid_audio.sources.base import BaseAudioProvider, ResolvedSource
from liquid_audio.sources.local import LocalLibraryProvider
from liquid_audio.sources.subsonic import SubsonicProvider
from liquid_audio.sources.archive_org import ArchiveOrgLosslessProvider
from liquid_audio.sources.saavn import SaavnProvider
from liquid_audio.sources.audius import AudiusProvider
from liquid_audio.sources.soundcloud import SoundCloudProvider
from liquid_audio.sources.ytmusic import YTMusicProvider

class SourceResolver:
    def __init__(self):
        self.local = LocalLibraryProvider()
        self.subsonic = SubsonicProvider()
        self.archive = ArchiveOrgLosslessProvider()
        self.saavn = SaavnProvider()
        self.audius = AudiusProvider()
        self.soundcloud = SoundCloudProvider()
        self.ytmusic = YTMusicProvider()
        # Pluggable Hi-Res / High Quality Studio Providers (Priority 3)
        self.pluggable_providers: List[BaseAudioProvider] = [self.saavn, self.audius, self.soundcloud]
        self._lookup_lock = threading.Lock()
        self._empty_artist_cache: Dict[str, float] = {}
        self._empty_album_cache: Dict[str, float] = {}

    _EMPTY_CACHE_TTL = 60.0

    def _is_empty_cached(self, cache: Dict[str, float], key: str) -> bool:
        now = time.monotonic()
        with self._lookup_lock:
            exp = cache.get(key)
            if exp is None:
                return False
            if now < exp:
                return True
            cache.pop(key, None)
            return False

    def _mark_empty_cached(self, cache: Dict[str, float], key: str) -> None:
        now = time.monotonic()
        with self._lookup_lock:
            if len(cache) >= 256:
                cache.clear()
            cache[key] = now + self._EMPTY_CACHE_TTL

    def register_provider(self, provider: BaseAudioProvider) -> None:
        self.pluggable_providers.append(provider)
        self.pluggable_providers.sort(key=lambda p: p.priority)

    def resolve(self, track_info: Dict[str, Any]) -> Tuple[Optional[ResolvedSource], List[Dict[str, Any]]]:
        """
        Lossless & Hi-Res Source Priority Chain:
        Priority 1: Local FLAC / ALAC / WAV Library
        Priority 2: Self-hosted Subsonic / Navidrome / Jellyfin Server
        Priority 3: Studio Hi-Res / 320kbps Stream Providers (JioSaavn Studio 320k / SoundCloud)
        Priority 4: YouTube Music Fallback (Opus / AAC Best Stream)
        """
        title = track_info.get("title", "").strip()
        artist = track_info.get("artist", "").strip()
        album = track_info.get("album", "").strip()
        duration = float(track_info.get("duration", 0.0) or 0.0)
        direct_path = track_info.get("path")

        # Fallback if title is empty but artist name was provided
        if not title and artist and artist != "Artist" and not artist.startswith("Artist •"):
            title = artist
            artist = ""

        # Check if incoming request is an Artist or Channel
        if not track_info.get("_skip_artist_lookup") and (
            track_info.get("type") == "artist" or (track_info.get("id") and str(track_info.get("id")).startswith("UC"))
        ):
            artist_id = track_info.get("id") or title or artist
            if artist_id and not self._is_empty_cached(self._empty_artist_cache, str(artist_id)):
                art_data = self.ytmusic.get_artist(artist_id)
                if art_data and art_data.get("tracks"):
                    top_song = art_data["tracks"][0]
                    if top_song.get("id") != artist_id and top_song.get("type") != "artist":
                        resolved_song, chain = self.resolve(top_song)
                        if resolved_song:
                            chain.insert(0, {
                                "priority": 4,
                                "name": "Artist Profile Resolver",
                                "checked": True,
                                "matched": True,
                                "details": f"Auto-resolved top hit for {art_data.get('name')}: \"{top_song.get('title')}\""
                            })
                            return resolved_song, chain
                else:
                    self._mark_empty_cached(self._empty_artist_cache, str(artist_id))

        # Check if incoming request is an Album
        if not track_info.get("_skip_album_lookup") and (
            track_info.get("type") == "album" or (track_info.get("id") and str(track_info.get("id")).startswith("MPREb_"))
        ):
            album_id = track_info.get("id")
            if album_id and not self._is_empty_cached(self._empty_album_cache, str(album_id)):
                album_data = self.ytmusic.get_album(album_id)
                if album_data and album_data.get("tracks"):
                    first_song = album_data["tracks"][0]
                    if first_song.get("id") != album_id and first_song.get("type") != "album":
                        resolved_song, chain = self.resolve(first_song)
                        if resolved_song:
                            return resolved_song, chain
                else:
                    self._mark_empty_cached(self._empty_album_cache, str(album_id))

        # Extract clean 11-char video ID from ID, URI, or URL
        def extract_vid(val):
            if not val:
                return None
            val = str(val).strip()
            if len(val) == 11 and re.match(r"^[a-zA-Z0-9_-]{11}$", val):
                return val
            m = re.search(r"(?:v=|youtu\.be\/|vi\/|embed\/|shorts\/)([a-zA-Z0-9_-]{11})", val)
            return m.group(1) if m else None

        direct_video_id = extract_vid(track_info.get("id")) or extract_vid(track_info.get("video_id")) or extract_vid(track_info.get("uri"))

        chain_log: List[Dict[str, Any]] = []
        saved_local_lossy: Optional[ResolvedSource] = None

        # 0. Direct Local File Playback
        if direct_path and os.path.exists(direct_path):
            is_lossless = any(direct_path.lower().endswith(ext) for ext in [".flac", ".alac", ".wav", ".aiff"])
            codec = os.path.splitext(direct_path)[1].replace(".", "").lower()
            res = ResolvedSource(
                provider="Local Library (Direct)",
                priority=1,
                uri=direct_path,
                codec=codec,
                is_lossless=is_lossless,
                title=title or os.path.basename(direct_path),
                artist=artist or "Local Storage",
                album=album,
                duration=duration,
                cover_url=track_info.get("cover_url"),
                extra_meta={"confidence": 1.0, "direct": True}
            )
            chain_log.append({"priority": 1, "name": "Host 1: Local Storage", "checked": True, "matched": True, "details": f"Direct file: {os.path.basename(direct_path)} ({codec.upper()})"})
            return res, chain_log

        # 0b. Direct URL / Explicit Stream Playback (Bypass fuzzy resolvers)
        if (track_info.get("direct_url_match") or track_info.get("is_direct_url")) and direct_video_id:
            res = ResolvedSource(
                provider="YouTube (Direct Link)",
                priority=4,
                uri=f"ytdl://{direct_video_id}",
                codec="opus",
                is_lossless=False,
                title=title or "YouTube Video",
                artist=artist or "YouTube",
                album=album or "Single",
                duration=duration,
                cover_url=track_info.get("cover_url"),
                extra_meta={"video_id": direct_video_id, "direct": True}
            )
            chain_log.append({
                "priority": 4,
                "name": "Host 4: YouTube (Direct Link)",
                "checked": True,
                "matched": True,
                "details": f"Direct link stream: {direct_video_id} (Exact Match)"
            })
            return res, chain_log

        # -------------------------------------------------------------
        # Host 1 (Priority 1): Check Local FLAC / ALAC / WAV Library (if present)
        # -------------------------------------------------------------
        has_local_files = self.local.is_available() and len(self.local.tracks) > 0
        if has_local_files and title and artist:
            chain_item_1 = {"priority": 1, "name": "Host 1: Local Lossless Library", "checked": True, "matched": False, "details": ""}
            local_match = self.local.resolve_track(title, artist, album, duration)
            if local_match:
                chain_item_1["matched"] = True
                confidence_pct = int(local_match.extra_meta.get("confidence", 1.0) * 100)
                chain_item_1["details"] = f"Found local {local_match.codec.upper()}: \"{local_match.title}\" ({confidence_pct}% match)"
                chain_log.append(chain_item_1)
                if local_match.is_lossless:
                    return local_match, chain_log
                saved_local_lossy = local_match
            else:
                chain_item_1["details"] = "Not found in local music folders."
                chain_log.append(chain_item_1)

        # -------------------------------------------------------------
        # Host 2 (Priority 2): Self-Hosted Subsonic / Navidrome / Jellyfin (if configured)
        # -------------------------------------------------------------
        if self.subsonic.is_available() and title and artist:
            chain_item_2 = {"priority": 2, "name": "Host 2: Subsonic / Navidrome Server", "checked": True, "matched": False, "details": ""}
            try:
                sub_match = self.subsonic.resolve_track(title, artist, album, duration)
                if sub_match:
                    chain_item_2["matched"] = True
                    chain_item_2["details"] = f"Found on {self.subsonic.name}: {sub_match.codec.upper()}"
                    chain_log.append(chain_item_2)
                    if sub_match.is_lossless:
                        return sub_match, chain_log
                else:
                    chain_item_2["details"] = "Track not found on remote self-hosted server."
                    chain_log.append(chain_item_2)
            except Exception as e:
                chain_item_2["details"] = f"Server query error: {e}"
                chain_log.append(chain_item_2)

        # -------------------------------------------------------------
        # Host 2b (Priority 2): Internet Archive Open Lossless FLAC
        # -------------------------------------------------------------
        chain_item_2b = {"priority": 2, "name": "Host 2b: Internet Archive (Lossless FLAC)", "checked": False, "matched": False, "details": ""}
        if title:
            chain_item_2b["checked"] = True
            try:
                arc_match = self.archive.resolve_track(title, artist, album, duration)
                if arc_match and arc_match.is_lossless:
                    chain_item_2b["matched"] = True
                    chain_item_2b["details"] = f"Found Lossless FLAC stream: \"{arc_match.title}\""
                    chain_log.append(chain_item_2b)
                    return arc_match, chain_log
                else:
                    chain_item_2b["details"] = "Not found in Archive FLAC collection."
                    chain_log.append(chain_item_2b)
            except Exception as e:
                chain_item_2b["details"] = f"Archive query error: {e}"
                chain_log.append(chain_item_2b)

        # -------------------------------------------------------------
        # Host 3 (Priority 3): Studio Hi-Res Stream Providers (JioSaavn 320k / SoundCloud)
        # -------------------------------------------------------------
        if title:
            for p in self.pluggable_providers:
                chain_item_p = {"priority": 3, "name": f"Host 3: {p.name}", "checked": True, "matched": False, "details": ""}
                try:
                    p_match = p.resolve_track(title, artist, album, duration)
                    if p_match:
                        chain_item_p["matched"] = True
                        chain_item_p["details"] = f"Matched {p.name}: {p_match.codec.upper()} ({p_match.extra_meta.get('bitrate_kbps') or 'HQ'} kbps)"
                        chain_log.append(chain_item_p)
                        return p_match, chain_log
                    else:
                        chain_item_p["details"] = f"Not found on {p.name}."
                except Exception as e:
                    chain_item_p["details"] = f"{p.name} query error: {e}"
                chain_log.append(chain_item_p)

        # -------------------------------------------------------------
        # Host 4 (Priority 4): YouTube Music Stream (Opus / AAC Fallback)
        # -------------------------------------------------------------
        chain_item_4 = {"priority": 4, "name": "Host 4: YouTube Music (Opus)", "checked": True, "matched": False, "details": ""}

        # Attempt A: Direct Video ID if provided
        if direct_video_id and len(direct_video_id) == 11:
            stream_uri = f"ytdl://{direct_video_id}"
            yt_match = ResolvedSource(
                provider="YouTube Music",
                priority=4,
                uri=stream_uri,
                codec="opus",
                is_lossless=False,
                title=title,
                artist=artist,
                album=album,
                duration=duration,
                cover_url=track_info.get("cover_url"),
                extra_meta={"video_id": direct_video_id}
            )
            chain_item_4["matched"] = True
            chain_item_4["details"] = f"Native ytdl stream: {direct_video_id} (Best Opus)"
            chain_log.append(chain_item_4)
            return yt_match, chain_log

        # Attempt B: Search YouTube Music for alternative candidate tracks
        if title:
            query = f"{artist} - {title}" if artist else title
            search_results = self.ytmusic.search(query, filter_type="songs", limit=5)
            if not search_results:
                search_results = self.ytmusic.search(title, filter_type="songs", limit=5)
            if not search_results:
                search_results = self.ytmusic.search(query, filter_type=None, limit=5)
            if not search_results:
                search_results = self.ytmusic.search(title, filter_type=None, limit=5)

            if search_results:
                for candidate in search_results:
                    cand_id = candidate.get("id")
                    if cand_id and len(cand_id) == 11:
                        stream_uri = f"ytdl://{cand_id}"
                        yt_match = ResolvedSource(
                            provider="YouTube Music",
                            priority=4,
                            uri=stream_uri,
                            codec="opus",
                            is_lossless=False,
                            title=candidate.get("title", title),
                            artist=candidate.get("artist", artist),
                            album=candidate.get("album", album),
                            duration=candidate.get("duration", duration),
                            cover_url=candidate.get("cover_url") or track_info.get("cover_url"),
                            extra_meta={"video_id": cand_id, "search_match": True}
                        )
                        chain_item_4["matched"] = True
                        chain_item_4["details"] = f"Resolved via search match: \"{candidate.get('title')}\" (ID: {cand_id})"
                        chain_log.append(chain_item_4)
                        return yt_match, chain_log

            chain_item_4["details"] = "No matching streams found on YouTube Music."
            chain_log.append(chain_item_4)

        # Fallback to local lossy track if found
        if saved_local_lossy:
            chain_log.append({"priority": 1, "name": "Local Storage (Lossy Fallback)", "checked": True, "matched": True, "details": "Using local MP3/AAC file."})
            return saved_local_lossy, chain_log

        return None, chain_log
