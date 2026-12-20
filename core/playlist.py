import re
import json
import requests
from typing import Dict, Any, Optional, List
from urllib.parse import urlparse, parse_qs

class PlaylistImporter:
    def __init__(self, ytmusic_provider=None):
        self.ytmusic = ytmusic_provider

    def import_playlist(self, url: str) -> Dict[str, Any]:
        url = url.strip()
        if "spotify.com" in url:
            return self._import_spotify(url)
        elif "youtube.com" in url or "youtu.be" in url:
            return self._import_youtube(url)
        else:
            return {"success": False, "error": "Unsupported playlist URL. Please provide a Spotify or YouTube playlist link."}

    def _import_spotify(self, url: str) -> Dict[str, Any]:
        # Extract ID and type (supports playlist, album, track)
        match = re.search(r"/(playlist|album|track)/([a-zA-Z0-9]+)", url)
        if not match:
            return {"success": False, "error": "Invalid Spotify playlist, album, or track URL."}

        item_type = match.group(1)
        item_id = match.group(2)
        embed_url = f"https://open.spotify.com/embed/{item_type}/{item_id}"

        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }

        try:
            r = requests.get(embed_url, headers=headers, timeout=8)
            if r.status_code != 200:
                return {"success": False, "error": f"Failed to fetch Spotify page (HTTP {r.status_code})"}

            match_data = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text)
            if not match_data:
                return {"success": False, "error": "Could not parse Spotify embed data."}

            data = json.loads(match_data.group(1))
            entity = data.get("props", {}).get("pageProps", {}).get("state", {}).get("data", {}).get("entity", {})

            playlist_title = entity.get("title") or entity.get("name") or "Imported Spotify Playlist"
            imgs = (entity.get("visualIdentity") or {}).get("image") or []
            cover_sources = (entity.get("coverArt") or {}).get("sources") or []
            cover_url = (imgs[-1].get("url") if imgs else None) or (cover_sources[-1].get("url") if cover_sources else None)
            raw_tracks = entity.get("trackList", [])

            tracks = []
            for t in raw_tracks:
                title = t.get("title", "")
                artist = t.get("subtitle", "")
                duration_ms = t.get("duration", 0)
                duration_sec = round(duration_ms / 1000.0, 1) if duration_ms else 0.0

                tracks.append({
                    "title": title,
                    "artist": artist,
                    "album": playlist_title if item_type == "album" else ("Single" if item_type == "track" else ""),
                    "duration": duration_sec,
                    "cover_url": cover_url,
                    "source": "spotify_import"
                })

            # If it's a single track and raw_tracks was empty, extract directly from entity
            if not tracks and (entity.get("name") or entity.get("title")):
                title = entity.get("name") or entity.get("title")
                artists = entity.get("artists", [])
                artist_name = ", ".join(a.get("name", "") for a in artists) if artists else entity.get("subtitle", "Spotify Artist")
                duration_ms = entity.get("duration", 0)
                tracks.append({
                    "title": title,
                    "artist": artist_name,
                    "album": "Single",
                    "duration": round(duration_ms / 1000.0, 1) if duration_ms else 0.0,
                    "cover_url": cover_url,
                    "source": "spotify_import"
                })

            if not tracks:
                return {"success": False, "error": "No playable tracks found in Spotify link."}

            return {
                "success": True,
                "title": playlist_title,
                "type": item_type,
                "track_count": len(tracks),
                "cover_url": cover_url,
                "tracks": tracks
            }
        except Exception as e:
            return {"success": False, "error": f"Spotify import failed: {e}"}

    def _import_youtube(self, url: str) -> Dict[str, Any]:
        # Extract playlist ID
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        playlist_id = query.get("list", [None])[0]
        video_ids_raw = query.get("video_ids", [None])[0]

        # Extract video ID (supports youtu.be/<id>, watch?v=<id>, embed/<id>, shorts/<id>)
        video_id_match = re.search(r"(?:v=|youtu\.be\/|vi\/|embed\/|shorts\/)([a-zA-Z0-9_-]{11})", url)
        video_id = video_id_match.group(1) if video_id_match else None

        if not playlist_id and not video_id and not video_ids_raw:
            return {"success": False, "error": "Could not identify a valid YouTube playlist or video ID from this URL."}

        try:
            # Case 0: Multi-video watch_videos link (?video_ids=ID1,ID2,...)
            if video_ids_raw:
                vid_list = [v.strip() for v in video_ids_raw.split(",") if re.match(r"^[a-zA-Z0-9_-]{11}$", v.strip())]
                tracks = []
                for vid in vid_list[:50]:
                    info = self.ytmusic.resolve_url_or_id(vid) if self.ytmusic else None
                    if info:
                        tracks.append(info)
                    else:
                        tracks.append({
                            "id": vid,
                            "title": f"YouTube Track ({vid})",
                            "artist": "YouTube",
                            "album": "Shared Playlist",
                            "duration": 0.0,
                            "cover_url": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                            "source": "ytmusic",
                        })
                if tracks:
                    return {
                        "success": True,
                        "title": "Shared Liked Mix",
                        "type": "playlist",
                        "track_count": len(tracks),
                        "cover_url": tracks[0].get("cover_url"),
                        "tracks": tracks,
                    }
            # Case 1: Playlist Import via ytmusicapi
            if self.ytmusic and self.ytmusic.yt and playlist_id:
                try:
                    data = self.ytmusic.yt.get_playlist(playlist_id, limit=100)
                    title = data.get("title", "YouTube Playlist")
                    tracks = []
                    for t in data.get("tracks", []):
                        artists = t.get("artists", [])
                        artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown Artist"
                        thumbnails = t.get("thumbnails", [])
                        cover = thumbnails[-1].get("url") if thumbnails else None
                        tracks.append({
                            "id": t.get("videoId"),
                            "title": t.get("title"),
                            "artist": artist_name,
                            "album": t.get("album", {}).get("name", "") if isinstance(t.get("album"), dict) else "",
                            "duration": float(t.get("duration_seconds", 0) or 0),
                            "cover_url": cover,
                            "source": "ytmusic"
                        })
                    if tracks:
                        return {
                            "success": True,
                            "title": title,
                            "type": "playlist",
                            "track_count": len(tracks),
                            "cover_url": data.get("thumbnails", [{}])[-1].get("url") if data.get("thumbnails") else None,
                            "tracks": tracks
                        }
                except Exception as e:
                    print(f"[PlaylistImporter] ytmusic playlist get error: {e}")

            # Case 2: Single Video / Track Import via ytmusicapi
            if self.ytmusic and self.ytmusic.yt and video_id and not playlist_id:
                try:
                    song_data = self.ytmusic.yt.get_song(video_id)
                    details = song_data.get("videoDetails", {})
                    title = details.get("title", "YouTube Track")
                    author = details.get("author", "YouTube")
                    length = float(details.get("lengthSeconds", 0) or 0)
                    thumbnails = details.get("thumbnail", {}).get("thumbnails", [])
                    cover = thumbnails[-1].get("url") if thumbnails else f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
                    track = {
                        "id": video_id,
                        "title": title,
                        "artist": author,
                        "album": "Single",
                        "duration": length,
                        "cover_url": cover,
                        "source": "ytmusic"
                    }
                    return {
                        "success": True,
                        "title": title,
                        "type": "track",
                        "track_count": 1,
                        "cover_url": cover,
                        "tracks": [track]
                    }
                except Exception as e:
                    print(f"[PlaylistImporter] ytmusic get_song error: {e}")

            # Case 3: Fallback to yt-dlp
            import yt_dlp
            ydl_opts = {
                "extract_flat": True,
                "skip_download": True,
                "quiet": True
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    return {"success": False, "error": "Could not extract video/playlist information from YouTube."}

                entries = info.get("entries")
                if entries:
                    title = info.get("title", "YouTube Playlist")
                    tracks = []
                    for entry in entries:
                        if not entry:
                            continue
                        tracks.append({
                            "id": entry.get("id"),
                            "title": entry.get("title", "YouTube Track"),
                            "artist": entry.get("uploader") or entry.get("channel") or "YouTube",
                            "album": title,
                            "duration": float(entry.get("duration", 0) or 0),
                            "cover_url": entry.get("thumbnails", [{}])[-1].get("url") if entry.get("thumbnails") else None,
                            "source": "ytmusic"
                        })
                    if tracks:
                        return {
                            "success": True,
                            "title": title,
                            "type": "playlist",
                            "track_count": len(tracks),
                            "cover_url": tracks[0].get("cover_url") if tracks else None,
                            "tracks": tracks
                        }
                else:
                    # Single video / audio track
                    title = info.get("title", "YouTube Track")
                    author = info.get("uploader") or info.get("channel") or info.get("artist") or "YouTube"
                    duration = float(info.get("duration", 0) or 0)
                    cover = info.get("thumbnail") or (info.get("thumbnails", [{}])[-1].get("url") if info.get("thumbnails") else None)
                    track = {
                        "id": info.get("id") or video_id,
                        "title": title,
                        "artist": author,
                        "album": "Single",
                        "duration": duration,
                        "cover_url": cover,
                        "source": "ytmusic"
                    }
                    return {
                        "success": True,
                        "title": title,
                        "type": "track",
                        "track_count": 1,
                        "cover_url": cover,
                        "tracks": [track]
                    }

            return {"success": False, "error": "No playable tracks found at this YouTube link."}
        except Exception as e:
            return {"success": False, "error": f"YouTube import failed: {e}"}
