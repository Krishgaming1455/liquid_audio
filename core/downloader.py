import os
import sys
import re
import requests
import tempfile
import threading
from pathlib import Path
from typing import Dict, Any, Optional, Callable

# Add deps directory to sys.path if not present
DEPS_PATH = str(Path(__file__).resolve().parent.parent.parent / "deps")
if DEPS_PATH not in sys.path:
    sys.path.insert(0, DEPS_PATH)

import yt_dlp
import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, APIC, TIT2, TPE1, TALB

from liquid_audio.config import config_manager

def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()

class TrackDownloader:
    def __init__(self, on_track_downloaded: Optional[Callable[[str], None]] = None):
        self.on_track_downloaded = on_track_downloaded
        self.downloading_ids = set()
        self._lock = threading.Lock()

    def download_track_async(self, track: Dict[str, Any], callback: Optional[Callable[[Dict[str, Any]], None]] = None) -> bool:
        title = track.get("title") or "Unknown Track"
        artist = track.get("artist") or "Unknown Artist"
        track_id = track.get("id") or track.get("video_id") or f"{title}::{artist}"
        with self._lock:
            if track_id in self.downloading_ids:
                return False
            self.downloading_ids.add(track_id)

        t = threading.Thread(target=self._download_worker, args=(track, track_id, callback), daemon=True)
        t.start()
        return True

    def _download_worker(self, track: Dict[str, Any], lock_id: str, callback: Optional[Callable[[Dict[str, Any]], None]] = None):
        track_id = track.get("id") or track.get("video_id") or ""
        title = track.get("title") or "Unknown Track"
        artist = track.get("artist") or "Unknown Artist"
        album = track.get("album") or "Unknown Album"
        cover_url = track.get("cover_url")
        target_format = config_manager.get("downloads", {}).get("format", "flac")
        download_dir = Path(config_manager.get("downloads", {}).get("dir", str(Path.home() / "Music" / "LiquidAudio")))
        download_dir.mkdir(parents=True, exist_ok=True)

        safe_artist = sanitize_filename(artist) or "Unknown Artist"
        safe_title = sanitize_filename(title) or "Unknown Track"
        out_filename = f"{safe_artist} - {safe_title}.{target_format}"
        final_dest = download_dir / out_filename

        result = {"success": False, "track_id": track_id or lock_id, "path": None, "error": None}

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_out_tmpl = os.path.join(tmpdir, "download.%(ext)s")
                if isinstance(track_id, str) and len(track_id) == 11 and not track_id.startswith("hist-"):
                    video_url = f"https://www.youtube.com/watch?v={track_id}"
                else:
                    video_url = track.get("uri") or f"ytsearch1:{artist} {title}"

                ydl_opts = {
                    "format": "bestaudio/best",
                    "outtmpl": tmp_out_tmpl,
                    "postprocessors": [{
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": target_format,
                        "preferredquality": "0",  # highest quality
                    }],
                    "quiet": True,
                    "no_warnings": True
                }

                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([video_url])

                # Find generated audio file
                generated_file = None
                for f in os.listdir(tmpdir):
                    if f.endswith(f".{target_format}"):
                        generated_file = os.path.join(tmpdir, f)
                        break

                if not generated_file or not os.path.exists(generated_file):
                    raise RuntimeError("Audio conversion failed; output file not created.")

                # Download album art
                cover_data = None
                cover_mime = "image/jpeg"
                if cover_url:
                    try:
                        r = requests.get(cover_url, timeout=10)
                        if r.status_code == 200:
                            cover_data = r.content
                            if "png" in r.headers.get("Content-Type", ""):
                                cover_mime = "image/png"
                    except Exception:
                        pass

                # Tag metadata and embed cover art
                if target_format == "flac":
                    audio = FLAC(generated_file)
                    audio["TITLE"] = [title]
                    audio["ARTIST"] = [artist]
                    audio["ALBUM"] = [album]
                    if cover_data:
                        pic = Picture()
                        pic.type = 3  # Cover (front)
                        pic.mime = cover_mime
                        pic.desc = "Front Cover"
                        pic.data = cover_data
                        audio.add_picture(pic)
                    audio.save()

                elif target_format == "mp3":
                    audio = MP3(generated_file)
                    if audio.tags is None:
                        audio.add_tags()
                    audio.tags.add(TIT2(encoding=3, text=title))
                    audio.tags.add(TPE1(encoding=3, text=artist))
                    audio.tags.add(TALB(encoding=3, text=album))
                    if cover_data:
                        audio.tags.add(APIC(
                            encoding=3,
                            mime=cover_mime,
                            type=3,
                            desc="Front Cover",
                            data=cover_data
                        ))
                    audio.save()

                # Move to destination
                import shutil
                shutil.move(generated_file, str(final_dest))

                result["success"] = True
                result["path"] = str(final_dest)

                if self.on_track_downloaded:
                    self.on_track_downloaded(str(final_dest))

        except Exception as e:
            result["error"] = str(e)
            print(f"[Downloader] Error downloading track {title}: {e}")

        finally:
            with self._lock:
                self.downloading_ids.discard(lock_id)
            if callback:
                callback(result)
