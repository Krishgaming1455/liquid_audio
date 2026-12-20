#!/usr/bin/env python3
"""Debug script to probe YTMusicProvider for small/less-known artists.
It attempts to resolve music videos for a handful of tracks that often
have low‑resolution or missing metadata (e.g., indie releases, regional
languages). Any failures are printed for manual inspection.
"""
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from liquid_audio.sources.ytmusic import YTMusicProvider

# List of test cases – tune as needed
TESTS = [
    {"title": "Dikz - Nevermind", "artist": "Dikz", "track_id": None},
    {"title": "サヨナラ – Bump of Chicken", "artist": "Bump of Chicken", "track_id": None},
    {"title": "Desconocido (Spanish)", "artist": "Unknown Artist", "track_id": None},
    {"title": "Крутая песня", "artist": "Некто", "track_id": None},
    {"title": "Un petit pas", "artist": "Claire", "track_id": None},
]

def main():
    provider = YTMusicProvider()
    for case in TESTS:
        try:
            res = provider.resolve_music_video(
                title=case["title"],
                artist=case["artist"],
                track_id=case.get("track_id"),
                track_type=None,
            )
            if res:
                print(f"PASS: {case['title']} -> {res.get('video_id')}, title: {res.get('title')}")
            else:
                print(f"FAIL: {case['title']} – no video found")
        except Exception as e:
            print(f"ERROR: {case['title']} – {e}")

if __name__ == "__main__":
    main()
