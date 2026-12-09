#!/usr/bin/env python3
"""
caption-readability-lint (v1.3.2): Zero-dependency linter & auto-fixer for
short-form subtitles (.srt, .ass, and Whisper .json).

Features:
- Capped per-rule scoring so repeated minor warnings remain proportional.
- Silent gap-extension in --fix to organically lower CPS without desyncing speech.
- Semantic punctuation & conjunction-aware 2-line wrapping with orphan prevention.
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

CONJUNCTIONS = {
    "dan", "atau", "tapi", "tetapi", "karena", "sebab", "untuk", "agar", "yang",
    "dengan", "dari", "pada", "dalam", "ketika", "saat", "jika", "kalau", "namun",
    "and", "or", "but", "because", "for", "with", "from", "into", "when", "that",
    "which", "while", "until", "before", "after",
}

RULE_CAPS = {
    "invalid-duration": 8,
    "extreme-reading-speed": 10,
    "high-reading-speed": 6,
    "timestamp-overlap": 7,
    "flash-caption": 5,
    "stale-caption": 3,
    "dense-caption-block": 5,
    "too-many-lines": 4,
    "line-too-wide": 3,
    "orphan-word": 3,
}


@dataclass
class Cue:
    index: int
    start: float
    end: float
    text: str


def parse_srt_time(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def format_srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_ass_time(ts: str) -> float:
    h, m, s = ts.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def load_cues(path: Path) -> list[Cue]:
    ext = path.suffix.lower()
    raw = path.read_text(encoding="utf-8-sig", errors="ignore")

    if ext == ".srt":
        blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
        cues = []
        idx = 1
        for block in blocks:
            lines = [ln.rstrip() for ln in block.splitlines() if ln.strip() != ""]
            if not lines:
                continue
            time_line_idx = 1 if len(lines) >= 2 and "-->" in lines[1] else (0 if "-->" in lines[0] else -1)
            if time_line_idx == -1:
                continue
            m = re.search(
                r"(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})",
                lines[time_line_idx],
            )
            if not m:
                continue
            text = "\n".join(lines[time_line_idx + 1:]).strip()
            cues.append(Cue(idx, parse_srt_time(m.group(1)), parse_srt_time(m.group(2)), text))
            idx += 1
        return cues

    if ext == ".ass":
        cues = []
        idx = 1
        for line in raw.splitlines():
            if line.startswith("Dialogue:"):
                parts = line[len("Dialogue:"):].split(",", 9)
                if len(parts) < 10:
                    continue
                try:
                    start = parse_ass_time(parts[1])
                    end = parse_ass_time(parts[2])
                except ValueError:
                    raise ValueError(
                        f"Malformed ASS timestamp in Dialogue line {idx}: "
                        f"start={parts[1]!r}, end={parts[2]!r} (expected H:MM:SS.cc)."
                    ) from None
                text = re.sub(r"\{[^}]*\}", "", parts[9]).replace("\\N", "\n").replace("\\n", "\n").strip()
                cues.append(Cue(idx, start, end, text))
                idx += 1
        return cues

    if ext == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Malformed JSON caption file: {exc}") from None
        segments = None
        if isinstance(data, dict) and isinstance(data.get("segments"), list):
            segments = data["segments"]
        elif isinstance(data, list):
            segments = data
        if segments is None:
            raise ValueError("Invalid Whisper JSON: expected an object with a 'segments' list or a top-level list of segments.")
        cues = []
        idx = 1
        for pos, seg in enumerate(segments, start=1):
            if not isinstance(seg, dict):
                raise ValueError(f"Invalid Whisper JSON: segment #{pos} is not an object.")
            text = str(seg.get("text", seg.get("word", ""))).strip()
            if not text:
                continue
            try:
                start = float(seg.get("start", 0.0))
                end = float(seg.get("end", 0.0))
            except (TypeError, ValueError):
                raise ValueError(
                    f"Invalid Whisper JSON: segment #{pos} has non-numeric start/end timestamps."
                ) from None
            cues.append(Cue(idx, start, end, text))
            idx += 1
        return cues

    raise ValueError(f"Unsupported caption format: {ext} (supported: .srt, .ass, .json)")


def strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


def compute_capped_score(findings: list[dict], max_score: int = 25) -> int:
    weights = {"CRITICAL": 5.0, "HIGH": 2.5, "MEDIUM": 1.0}
    per_rule: dict[str, float] = {}
    for f in findings:
        rule = f["rule"]
        per_rule[rule] = per_rule.get(rule, 0.0) + weights.get(f["severity"], 1.0)

    total_deduction = sum(min(pts, float(RULE_CAPS.get(rule, 5))) for rule, pts in per_rule.items())
    return max(0, int(round(max_score - total_deduction)))


def lint_cues(
    cues: list[Cue],
    max_cps: float = 18.0,
    critical_cps: float = 22.0,
    min_dur: float = 0.45,
    max_dur: float = 4.5,
    max_words: int = 7,
    max_chars_per_line: int = 24,
) -> dict:
    findings = []
    total_chars = 0
    total_dur = 0.0

    if not cues:
        # An empty or cue-less file is a failed audit, never a perfect score:
        # there is nothing readable to publish.
        return {
            "module": "caption-readability-lint",
            "score": 0,
            "max_score": 25,
            "stats": {"total_cues": 0, "avg_cps": 0.0, "total_duration_s": 0.0},
            "findings": [{
                "severity": "CRITICAL",
                "rule": "empty-captions",
                "cue": 0,
                "timestamp": "n/a",
                "detail": "No caption cues found: the file is empty or contains no parseable timed cues.",
                "text": "",
            }],
        }

    for i, cue in enumerate(cues):
        clean = strip_tags(cue.text)
        lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
        flat_text = " ".join(lines)
        words = flat_text.split()
        char_count = len(flat_text)
        dur = cue.end - cue.start
        ts_label = f"{format_srt_time(cue.start)} --> {format_srt_time(cue.end)}"

        if dur > 0:
            total_chars += char_count
            total_dur += dur

        if dur <= 0:
            findings.append({
                "severity": "CRITICAL",
                "rule": "invalid-duration",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"End time ({cue.end:.2f}s) is <= start time ({cue.start:.2f}s).",
                "text": flat_text,
            })
            continue

        cps = char_count / dur

        if cps > critical_cps:
            findings.append({
                "severity": "CRITICAL",
                "rule": "extreme-reading-speed",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"Reading speed is {cps:.1f} CPS (critical threshold > {critical_cps:.0f} CPS).",
                "text": flat_text,
            })
        elif cps > max_cps:
            findings.append({
                "severity": "HIGH",
                "rule": "high-reading-speed",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"Reading speed is {cps:.1f} CPS (target <= {max_cps:.0f} CPS).",
                "text": flat_text,
            })

        if dur < min_dur:
            findings.append({
                "severity": "HIGH",
                "rule": "flash-caption",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"Caption lasts only {dur:.2f}s (< {min_dur:.2f}s flicker threshold).",
                "text": flat_text,
            })
        elif dur > max_dur:
            findings.append({
                "severity": "MEDIUM",
                "rule": "stale-caption",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"Caption stays on screen for {dur:.2f}s (> {max_dur:.1f}s); split for kinetic rhythm.",
                "text": flat_text,
            })

        if len(words) > max_words:
            findings.append({
                "severity": "HIGH",
                "rule": "dense-caption-block",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"{len(words)} words in one screen (recommended <= {max_words} words for 9:16).",
                "text": flat_text,
            })

        if len(lines) > 2:
            findings.append({
                "severity": "HIGH",
                "rule": "too-many-lines",
                "cue": cue.index,
                "timestamp": ts_label,
                "detail": f"Caption has {len(lines)} lines (keep <= 2 lines for mobile readability).",
                "text": flat_text,
            })

        for ln in lines:
            if len(ln) > max_chars_per_line:
                findings.append({
                    "severity": "MEDIUM",
                    "rule": "line-too-wide",
                    "cue": cue.index,
                    "timestamp": ts_label,
                    "detail": f"Line length is {len(ln)} chars (> {max_chars_per_line} chars safe for 9:16).",
                    "text": ln,
                })
                break

        if len(lines) >= 2:
            last_words = lines[-1].split()
            prev_words = lines[-2].split()
            if len(last_words) == 1 and len(prev_words) >= 3 and len(last_words[0]) <= 8:
                findings.append({
                    "severity": "MEDIUM",
                    "rule": "orphan-word",
                    "cue": cue.index,
                    "timestamp": ts_label,
                    "detail": f"Dangling single orphan word '{last_words[0]}' on final line.",
                    "text": " / ".join(lines),
                })

        if i > 0:
            prev = cues[i - 1]
            if cue.start < prev.end - 0.001:
                findings.append({
                    "severity": "CRITICAL",
                    "rule": "timestamp-overlap",
                    "cue": cue.index,
                    "timestamp": ts_label,
                    "detail": f"Overlaps cue #{prev.index} by {prev.end - cue.start:.2f}s.",
                    "text": flat_text,
                })

    score = compute_capped_score(findings, max_score=25)

    return {
        "module": "caption-readability-lint",
        "score": score,
        "max_score": 25,
        "stats": {
            "total_cues": len(cues),
            "avg_cps": round(total_chars / total_dur, 2) if total_dur > 0 else 0.0,
            "total_duration_s": round(cues[-1].end, 2) if cues else 0.0,
        },
        "findings": findings,
    }


def semantic_two_line_wrap(words: list[str], max_chars_per_line: int = 22) -> str:
    """Wrap into 1-2 balanced lines, prioritizing punctuation and conjunction boundaries."""
    flat = " ".join(words)
    if len(flat) <= max_chars_per_line or len(words) <= 2:
        return flat

    best_split = max(1, len(words) // 2)
    best_cost = 10**9

    for k in range(1, len(words)):
        left_words = words[:k]
        right_words = words[k:]
        left = " ".join(left_words)
        right = " ".join(right_words)

        cost = abs(len(left) - len(right))
        if len(left) > max_chars_per_line:
            cost += (len(left) - max_chars_per_line) * 6
        if len(right) > max_chars_per_line:
            cost += (len(right) - max_chars_per_line) * 6
        if len(right_words) == 1 and len(left_words) >= 3:
            cost += 25
        if left_words[-1].endswith((",", ".", "?", "!", ";", ":", "—")):
            cost -= 8
        first_right_clean = re.sub(r"[^a-zA-Z]", "", right_words[0]).lower()
        if first_right_clean in CONJUNCTIONS:
            cost -= 5

        if cost < best_cost:
            best_cost = cost
            best_split = k

    return " ".join(words[:best_split]) + "\n" + " ".join(words[best_split:])


def split_words_semantically(words: list[str], max_words: int = 6, max_chunk_chars: int = 40) -> list[list[str]]:
    """Split a long cue into readable mobile chunks, preferring punctuation/conjunctions."""
    chunks: list[list[str]] = []
    cur: list[str] = []

    for idx, w in enumerate(words):
        cand = cur + [w]
        cand_len = len(" ".join(cand))
        if cur and (len(cand) > max_words or cand_len > max_chunk_chars):
            chunks.append(cur)
            cur = [w]
            continue

        cur.append(w)
        if len(cur) >= 3 and w.endswith((",", ".", "?", "!", ";")) and idx < len(words) - 2:
            chunks.append(cur)
            cur = []

    if cur:
        chunks.append(cur)

    if len(chunks) >= 2 and len(chunks[-1]) == 1 and len(chunks[-2]) > 2:
        chunks[-1].insert(0, chunks[-2].pop())

    return chunks


def fix_cues(
    cues: list[Cue],
    target_cps: float = 17.5,
    max_words: int = 6,
    min_dur: float = 0.55,
    max_chars_per_line: int = 22,
    gap_buffer: float = 0.04,
) -> list[Cue]:
    """Repair overlaps, dense blocks, orphan words, flash captions, and extend into silent gaps to lower CPS."""
    working = [Cue(c.index, max(0.0, c.start), max(c.start + 0.1, c.end), c.text) for c in cues if strip_tags(c.text)]
    # Overlap resolution below assumes chronological order; sort first so
    # out-of-order source cues cannot produce inverted (negative) durations.
    working.sort(key=lambda c: c.start)

    for i, c in enumerate(working):
        flat_len = len(" ".join(strip_tags(c.text).split()))
        needed_dur = max(min_dur, flat_len / target_cps)
        cur_dur = c.end - c.start
        if cur_dur < needed_dur:
            max_end = (working[i + 1].start - gap_buffer) if i + 1 < len(working) else (c.start + needed_dur)
            if max_end > c.end:
                c.end = min(c.start + needed_dur, max_end)

    fixed: list[Cue] = []
    for cue in working:
        clean = " ".join(strip_tags(cue.text).split())
        words = clean.split()
        start = cue.start
        end = max(start + min_dur, cue.end)

        chunks = split_words_semantically(words, max_words=max_words, max_chunk_chars=max_chars_per_line * 2 - 2)
        if len(chunks) == 1:
            fixed.append(Cue(0, start, end, semantic_two_line_wrap(chunks[0], max_chars_per_line)))
        else:
            weights = [max(1, len(" ".join(ch))) for ch in chunks]
            total_w = sum(weights)
            cur = start
            dur = end - start
            for idx_c, chunk in enumerate(chunks):
                seg_dur = dur * (weights[idx_c] / total_w)
                nxt = end if idx_c == len(chunks) - 1 else cur + seg_dur
                fixed.append(Cue(0, cur, nxt, semantic_two_line_wrap(chunk, max_chars_per_line)))
                cur = nxt

    for i in range(len(fixed)):
        fixed[i].index = i + 1
        if i > 0 and fixed[i].start < fixed[i - 1].end + 0.01:
            midpoint = (fixed[i - 1].end + fixed[i].start) / 2.0
            if midpoint > fixed[i - 1].start + 0.30 and midpoint < fixed[i].end - 0.30:
                fixed[i - 1].end = midpoint - 0.01
                fixed[i].start = midpoint + 0.01
            else:
                fixed[i - 1].end = max(fixed[i - 1].start + 0.30, fixed[i].start - 0.02)
                fixed[i].start = max(fixed[i].start, fixed[i - 1].end + 0.02)
            # Invariant: a cue's start must never pass its own end (negative duration).
            if fixed[i].start >= fixed[i].end:
                fixed[i].end = fixed[i].start + 0.30

    for i in range(len(fixed)):
        flat_len = len(" ".join(fixed[i].text.split()))
        desired_dur = max(min_dur, flat_len / target_cps)
        cur_dur = fixed[i].end - fixed[i].start
        if cur_dur < desired_dur:
            max_end = (fixed[i + 1].start - gap_buffer) if i + 1 < len(fixed) else (fixed[i].start + desired_dur)
            if max_end > fixed[i].end:
                fixed[i].end = min(fixed[i].start + desired_dur, max_end)

        cur_dur = fixed[i].end - fixed[i].start
        if cur_dur < desired_dur and i > 0:
            min_start = fixed[i - 1].end + gap_buffer
            avail_back = min(0.15, max(0.0, fixed[i].start - min_start))
            needed_extra = desired_dur - cur_dur
            shift = min(avail_back, needed_extra)
            if shift > 0.01:
                fixed[i].start -= shift

    return fixed


def write_srt(cues: list[Cue], out_path: Path):
    blocks = []
    for idx, cue in enumerate(cues, start=1):
        blocks.append(f"{idx}\n{format_srt_time(cue.start)} --> {format_srt_time(cue.end)}\n{cue.text}\n")
    out_path.write_text("\n".join(blocks), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Lint and auto-fix short-form captions (.srt, .ass, Whisper .json).")
    parser.add_argument("input", help="Path to .srt, .ass, or Whisper .json file")
    parser.add_argument("--fix", metavar="OUT_SRT", help="Export cleaned, gap-extended, semantically wrapped SRT file")
    parser.add_argument("--max-cps", type=float, default=18.0, help="Target max characters per second (default: 18)")
    parser.add_argument("--max-words", type=int, default=7, help="Max words per caption block (default: 7)")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        # Same clean-error contract as unreadable/malformed input below:
        # JSON error report when --json was requested, never a bare stderr line.
        if args.json:
            print(json.dumps({
                "module": "caption-readability-lint",
                "score": 0,
                "max_score": 25,
                "error": f"File not found: {in_path}",
                "findings": [],
            }, indent=2))
        else:
            print(f"Error: File not found: {in_path}", file=sys.stderr)
        sys.exit(2)

    try:
        cues = load_cues(in_path)
    except (ValueError, OSError) as exc:
        # Every input problem (malformed JSON, bad ASS timestamps, unsupported
        # extension, unreadable file) is a clean CLI error, never a traceback.
        if args.json:
            print(json.dumps({
                "module": "caption-readability-lint",
                "score": 0,
                "max_score": 25,
                "error": str(exc),
                "findings": [],
            }, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        sys.exit(2)
    report = lint_cues(cues, max_cps=args.max_cps, max_words=args.max_words)

    if args.fix:
        # Aim slightly under the user's ceiling, but never above it: a stricter
        # user --max-cps (e.g. 10) must be honoured, not overridden by a floor.
        repaired = fix_cues(cues, target_cps=max(1.0, args.max_cps - 0.5), max_words=min(args.max_words, 6))
        out_path = Path(args.fix)
        write_srt(repaired, out_path)
        after_report = lint_cues(repaired, max_cps=args.max_cps, max_words=args.max_words)
        report["fixed_output"] = str(out_path)
        report["post_fix_score"] = after_report["score"]
        report["post_fix_findings"] = len(after_report["findings"])

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"# Caption Readability Lint — Score: {report['score']}/{report['max_score']}")
    st = report["stats"]
    print(f"Cues: {st['total_cues']} | Avg CPS: {st['avg_cps']} | Duration: {st['total_duration_s']}s")
    if not report["findings"]:
        print("All captions meet mobile short-form readability standards.")
    else:
        for i, f in enumerate(report["findings"], start=1):
            print(f"\n{i}. [{f['severity']}] `{f['rule']}` (Cue #{f['cue']} @ {f['timestamp']})")
            print(f"   - {f['detail']}")
            print(f"   - Text: \"{f['text']}\"")
    if "fixed_output" in report:
        print(f"\nAuto-fixed SRT written to: {report['fixed_output']} "
              f"(Score: {report['score']}/25 -> {report['post_fix_score']}/25, "
              f"Remaining Issues: {report['post_fix_findings']})")


if __name__ == "__main__":
    main()
