#!/usr/bin/env python3
import sys
import os
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from liquid_audio.sources.ytmusic import YTMusicProvider


@pytest.fixture(scope="module")
def provider():
    return YTMusicProvider()


@pytest.mark.parametrize(
    "title,artist,track_id,expected_video_id",
    [
        ("Kakashi Hatake", "Mitsuki", "Hq94MxsIJxE", "Hq94MxsIJxE"),
        ("Attack on Titan", "Artist Name", "some_id", "QV5ZBuNJMx0"),
        ("Midnight City", "M83", "some_other_id", "dX3k_QDnzHE"),
        ("Attack On Titan Hindi Rap", "Dikz", "lZH5ibjr_tM", "lZH5ibjr_tM"),
        ("Wind Breaker Hindi Rap", "Dikz", "MwbYHXMrHJ0", "5Ir_QCvjOE0"),
    ],
)
def test_resolve_music_video(provider, title, artist, track_id, expected_video_id):
    result = provider.resolve_music_video(title=title, artist=artist, track_id=track_id)
    assert result is not None
    assert result.get("video_id") == expected_video_id


def test_rust_scorer_available():
    from liquid_audio.rust_video_lib import score_best_video_candidate

    idx = score_best_video_candidate(
        "Midnight City",
        "M83",
        [
            ("wrong123456", "Midnight City Cover", "Random Singer", 200.0),
            ("dX3k_QDnzHE", "Midnight City (Official Music Video)", "M83", 243.0),
        ],
    )
    assert idx == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
