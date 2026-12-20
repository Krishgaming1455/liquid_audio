use pyo3::prelude::*;
use std::collections::HashSet;

fn is_stop_word(w: &str) -> bool {
    matches!(
        w,
        "official"
            | "music"
            | "video"
            | "audio"
            | "lyrics"
            | "lyric"
            | "hd"
            | "4k"
            | "ft"
            | "feat"
            | "by"
            | "the"
            | "a"
            | "an"
            | "full"
            | "song"
            | "english"
            | "japanese"
            | "korean"
            | "spanish"
            | "french"
            | "german"
            | "italian"
            | "chinese"
            | "russian"
            | "version"
            | "ver"
    )
}

fn tokenize(s: &str) -> HashSet<String> {
    let cleaned: String = s
        .to_lowercase()
        .chars()
        .map(|c| if c.is_alphanumeric() { c } else { ' ' })
        .collect();
    cleaned
        .split_whitespace()
        .filter(|w| w.chars().count() > 1 && !is_stop_word(w))
        .map(|w| w.to_string())
        .collect()
}

fn raw_tokenize(s: &str) -> HashSet<String> {
    s.to_lowercase()
        .chars()
        .map(|c| if c.is_alphanumeric() { c } else { ' ' })
        .collect::<String>()
        .split_whitespace()
        .map(|w| w.to_string())
        .collect()
}

fn contains_word(text: &str, word: &str) -> bool {
    text.split(|c: char| !c.is_alphanumeric())
        .any(|w| w == word)
}

fn strip_paren_tags(title: &str) -> String {
    let mut out = String::with_capacity(title.len());
    let mut chars = title.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '(' || c == '[' {
            let close = if c == '(' { ')' } else { ']' };
            let mut inner = String::new();
            let mut closed = false;
            for ic in chars.by_ref() {
                if ic == close {
                    closed = true;
                    break;
                }
                inner.push(ic);
            }
            let lower = inner.to_lowercase();
            if closed && (lower.starts_with("from ") || lower.starts_with("feat.")) {
                continue;
            }
            out.push(c);
            out.push_str(&inner);
            if closed {
                out.push(close);
            }
        } else {
            out.push(c);
        }
    }
    out.trim().to_string()
}

fn extract_variants(s: &str) -> HashSet<String> {
    const VARIANTS: &[&str] = &[
        "live",
        "acoustic",
        "remix",
        "cover",
        "instrumental",
        "sped",
        "slowed",
        "reverb",
        "nightcore",
        "8d",
        "demo",
        "edit",
    ];
    s.to_lowercase()
        .chars()
        .map(|c| if c.is_alphanumeric() { c } else { ' ' })
        .collect::<String>()
        .split_whitespace()
        .filter(|w| VARIANTS.contains(w))
        .map(|w| w.to_string())
        .collect()
}

#[pyfunction]
fn score_best_video_candidate(
    query_title: &str,
    query_artist: &str,
    candidates: Vec<(String, String, String, f64)>,
) -> PyResult<Option<usize>> {
    let clean_title = strip_paren_tags(query_title);
    let primary_part = clean_title
        .split(|c| c == '(' || c == '[' || c == '|' || c == '-')
        .next()
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .unwrap_or(&clean_title);

    let mut primary_tokens = tokenize(primary_part);
    let mut target_tokens = tokenize(&clean_title);
    let use_raw = target_tokens.is_empty();
    if use_raw {
        target_tokens = raw_tokenize(&clean_title);
        primary_tokens = raw_tokenize(primary_part);
    }
    if primary_tokens.is_empty() {
        primary_tokens = target_tokens.clone();
    }

    let artist_lower = query_artist.trim().to_lowercase();
    let artist_tokens = if artist_lower.is_empty()
        || matches!(
            artist_lower.as_str(),
            "unknown artist" | "youtube music" | "local storage" | "artist name" | "artist"
        ) {
        HashSet::new()
    } else {
        tokenize(query_artist.split(',').next().unwrap_or(query_artist))
    };

    let query_lower = query_title.to_lowercase();
    let query_variants = extract_variants(query_title);
    let skip_words = [
        "reaction",
        "tutorial",
        "karaoke",
        "slowed",
        "reverb",
        "instrumental",
        "cover",
        "shorts",
        "short",
    ];

    let mut best_idx: Option<usize> = None;
    let mut best_score: (i32, i32, i32, i32, i32) = (-1, -1, -1, -1, -1);

    for (idx, (cid, c_title, c_artist, _dur)) in candidates.iter().enumerate() {
        if cid.len() != 11 {
            continue;
        }
        let c_lower = c_title.to_lowercase();
        if skip_words
            .iter()
            .any(|sw| contains_word(&c_lower, sw) && !contains_word(&query_lower, sw))
        {
            continue;
        }
        if extract_variants(c_title) != query_variants {
            continue;
        }

        let cand_title_tokens = if use_raw {
            raw_tokenize(c_title)
        } else {
            tokenize(c_title)
        };
        let cand_artist_tokens = tokenize(c_artist);
        let mut cand_all_tokens = cand_title_tokens.clone();
        cand_all_tokens.extend(cand_artist_tokens.iter().cloned());

        let filtered_primary: HashSet<String> = primary_tokens
            .difference(&artist_tokens)
            .cloned()
            .collect();
        let eff_primary = if filtered_primary.is_empty() {
            &primary_tokens
        } else {
            &filtered_primary
        };

        let p_overlap = if eff_primary.is_empty() {
            0.0
        } else {
            eff_primary.intersection(&cand_title_tokens).count() as f64
                / eff_primary.len() as f64
        };
        let t_overlap = if target_tokens.is_empty() {
            0.0
        } else {
            target_tokens.intersection(&cand_title_tokens).count() as f64
                / target_tokens.len() as f64
        };

        if p_overlap < 0.5 || t_overlap < 0.34 {
            continue;
        }

        let (artist_tier, artist_overlap) = if artist_tokens.is_empty() {
            (2, 1.0)
        } else {
            let direct_ov = artist_tokens.intersection(&cand_artist_tokens).count() as f64
                / artist_tokens.len() as f64;
            let any_ov = artist_tokens.intersection(&cand_all_tokens).count() as f64
                / artist_tokens.len() as f64;
            if direct_ov > 0.0 {
                (3, direct_ov)
            } else if any_ov > 0.0 && p_overlap >= 0.75 {
                (2, any_ov)
            } else {
                continue;
            }
        };

        let official_bonus = if c_lower.contains("official") { 1 } else { 0 };
        let score = (
            artist_tier,
            (artist_overlap * 100.0) as i32,
            (p_overlap * 100.0) as i32,
            (t_overlap * 100.0) as i32,
            official_bonus,
        );

        if score > best_score {
            best_score = score;
            best_idx = Some(idx);
        }
    }

    Ok(best_idx)
}

#[pymodule]
fn rust_video_lib(_py: Python, m: &PyModule) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(score_best_video_candidate, m)?)?;
    Ok(())
}
