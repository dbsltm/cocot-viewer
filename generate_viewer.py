#!/usr/bin/env python3
"""
Generate a lightweight CoCoT viewer for GitHub Pages deployment.

Creates a subset of datapoints (configurable via --max-samples) and copies
only the required images. Output is self-contained for deployment to
GitHub Pages.

Usage:
    python cocot-viewer/generate_viewer.py
    python cocot-viewer/generate_viewer.py --max-samples 50

Deploy:
    Copy the cocot-viewer/ contents to your gh-pages branch or docs/ folder.
"""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
DATA_DIR = PROJECT_ROOT / "data"
MOMENTS_ROOT = PROJECT_ROOT / "MoMentS" / "data"
COCOT_VIEWER_DIR = Path(__file__).resolve().parent
NUM_VIDEO_FRAMES = 6

DEFAULT_MAX_SAMPLES = 30


def load_vague_benchmark():
    path = DATA_DIR / "vague" / "test.json"
    if not path.exists():
        return {}
    with open(path) as f:
        data = json.load(f)
    return {str(item["id"]): {"image_path": f"data/vague/images/{item['image']}", "image_file": item["image"]} for item in data}


def load_moments_benchmark():
    test_path = DATA_DIR / "moments" / "test.json"
    if test_path.exists():
        with open(test_path) as f:
            data = json.load(f)
        return {str(item["id"]): {"image_path": f"data/moments/videos/{item['video']}", "movie_title": item.get("movie_title", "")} for item in data}

    return load_moments_from_questions()


def _get_cached_frame_paths(video_url, t_i, t_j, cache_dir):
    duration = t_j - t_i
    n_frames = NUM_VIDEO_FRAMES if duration > 0 and NUM_VIDEO_FRAMES > 0 else 1
    if n_frames == 1:
        timestamps = [(t_i + t_j) / 2]
    else:
        step = duration / (n_frames + 1)
        timestamps = [t_i + step * (k + 1) for k in range(n_frames)]
    return [str(cache_dir / f"{hashlib.md5(f'{video_url}_{ts:.1f}'.encode()).hexdigest()}.jpg") for ts in timestamps]


def load_moments_from_questions():
    questions_path = MOMENTS_ROOT / "validation" / "moments_validation_questions.json"
    if not questions_path.exists():
        return {}
    with open(questions_path) as f:
        questions = json.load(f)
    cache_dir = DATA_DIR / "moments" / "frames_cache"
    lookup = {}
    for item in questions:
        qid = item["question_id"]
        video_url = item.get("video_url", "")
        t_i, t_j = float(item.get("t_i", 0)), float(item.get("t_j", 0))
        frame_paths = _get_cached_frame_paths(video_url, t_i, t_j, cache_dir)
        existing = [p for p in frame_paths if Path(p).exists()]
        lookup[str(qid)] = {
            "image_path": existing[0] if existing else "",
            "frame_paths": existing,
            "video_url": video_url,
            "movie_title": item.get("movie_title", ""),
        }
    return lookup


EXCLUDED_MODELS = {"o3mini", "phi35v", "gemini25", "idefics3"}


def collect_output_files(benchmark):
    files = {}
    for p in sorted(OUTPUTS_DIR.glob(f"{benchmark}_*.json")):
        name = p.stem
        parts = name.split("_")
        if len(parts) < 3:
            continue
        condition = parts[-1]
        if condition not in ("direct", "cot", "cocot"):
            continue
        model_key = "_".join(parts[1:-1])
        if model_key in EXCLUDED_MODELS:
            continue
        files[(model_key, condition)] = p
    return files


def _load_cocot_correct_ids(output_files):
    """Build {model_key: set_of_sample_ids_correct_under_cocot}."""
    cocot_correct = {}
    for (model_key, condition), fpath in output_files.items():
        if condition != "cocot":
            continue
        try:
            with open(fpath) as f:
                data = json.load(f)
            ids = set()
            for s in data.get("samples", []):
                if s.get("prediction", "").upper() == s.get("answer", "").upper():
                    ids.add(str(s.get("id", "")))
            cocot_correct[model_key] = ids
        except Exception:
            pass
    return cocot_correct


def _select_samples(all_samples, condition, model_key, cocot_correct, max_samples):
    """Smart sample selection.

    For direct/cot: pick ~half correct and ~half wrong, where the wrong
    ones are cases where cocot got it right (cocot-advantage cases).
    For cocot: just take first N.
    """
    if condition == "cocot" or model_key not in cocot_correct:
        return all_samples[:max_samples]

    correct_under_cocot = cocot_correct[model_key]

    correct_here = []
    wrong_cocot_advantage = []
    wrong_other = []
    for s in all_samples:
        sid = str(s.get("id", ""))
        is_correct = s.get("prediction", "").upper() == s.get("answer", "").upper()
        if is_correct:
            correct_here.append(s)
        elif sid in correct_under_cocot:
            wrong_cocot_advantage.append(s)
        else:
            wrong_other.append(s)

    half = max_samples // 2
    selected_correct = correct_here[:half]
    wrong_budget = max_samples - len(selected_correct)
    selected_wrong = wrong_cocot_advantage[:wrong_budget]
    remaining = wrong_budget - len(selected_wrong)
    if remaining > 0:
        selected_wrong.extend(wrong_other[:remaining])

    return selected_correct + selected_wrong


def build_viewer_data(max_samples: int):
    data_out_dir = COCOT_VIEWER_DIR / "data"
    vague_images_dir = data_out_dir / "vague" / "images"
    moments_frames_dir = data_out_dir / "moments" / "frames"
    vague_images_dir.mkdir(parents=True, exist_ok=True)
    moments_frames_dir.mkdir(parents=True, exist_ok=True)

    manifest = {}
    images_to_copy = set()

    for bench_name, load_fn in [("vague", load_vague_benchmark), ("moments", load_moments_benchmark)]:
        bench_lookup = load_fn()
        output_files = collect_output_files(bench_name)

        if not output_files:
            print(f"No output files found for {bench_name}")
            continue

        cocot_correct = _load_cocot_correct_ids(output_files)

        bench_manifest = {}
        for (model_key, condition), fpath in output_files.items():
            try:
                with open(fpath) as f:
                    data = json.load(f)
            except Exception as e:
                print(f"  Error reading {fpath}: {e}")
                continue

            all_samples = data.get("samples", [])
            samples_subset = _select_samples(
                all_samples, condition, model_key, cocot_correct, max_samples)

            n_cocot_advantage = 0
            samples_out = []
            for s in samples_subset:
                sid = str(s.get("id", ""))
                bench_info = bench_lookup.get(sid, {})
                img_path = bench_info.get("image_path", "")
                img_file = bench_info.get("image_file", "")
                frame_paths = bench_info.get("frame_paths", [])

                if bench_name == "vague" and img_file:
                    src = DATA_DIR / "vague" / "images" / img_file
                    if src.exists():
                        images_to_copy.add((str(src), str(vague_images_dir / img_file)))

                frame_paths_rel = []
                for fp in frame_paths:
                    if Path(fp).exists():
                        fname = Path(fp).name
                        images_to_copy.add((fp, str(moments_frames_dir / fname)))
                        frame_paths_rel.append(f"data/moments/frames/{fname}")
                if frame_paths_rel and not img_path:
                    img_path = frame_paths_rel[0]

                is_correct = (s.get("prediction", "").upper() == s.get("answer", "").upper()) if s.get("answer") else None
                cocot_got_right = sid in cocot_correct.get(model_key, set())
                if is_correct is False and cocot_got_right:
                    n_cocot_advantage += 1

                entry = {
                    "id": sid,
                    "question": s.get("question", ""),
                    "choices": s.get("choices", []),
                    "answer": s.get("answer", ""),
                    "prediction": s.get("prediction", ""),
                    "correct": is_correct,
                    "response": s.get("response", ""),
                    "layers": s.get("layers", {}),
                    "image_path": img_path,
                    "frame_paths": frame_paths_rel,
                    "video_url": bench_info.get("video_url", ""),
                    "movie_title": bench_info.get("movie_title", ""),
                }
                samples_out.append(entry)

            metrics = data.get("metrics") or {}
            run_key = f"{model_key}__{condition}"

            run_data = {
                "model": model_key,
                "condition": condition,
                "metrics": metrics,
                "num_samples": len(samples_out),
                "correct": sum(1 for s in samples_out if s["correct"] is True),
                "samples": samples_out,
            }
            bench_manifest[run_key] = run_data
            tag = f", {n_cocot_advantage} cocot-advantage" if condition in ("direct", "cot") and n_cocot_advantage else ""
            print(f"  {bench_name} | {model_key} | {condition}: {len(samples_out)} samples (of {len(all_samples)}{tag})")

        manifest[bench_name] = bench_manifest

    for src, dst in images_to_copy:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    print(f"\nCopied {len(images_to_copy)} images")

    return manifest


def generate_html(manifest):
    html_path = COCOT_VIEWER_DIR / "index.html"
    manifest_json = json.dumps(manifest, ensure_ascii=False)

    with open(COCOT_VIEWER_DIR / "template.html") as f:
        template = f.read()

    html = template.replace("/*__VIEWER_DATA__*/", manifest_json)

    with open(html_path, "w") as f:
        f.write(html)

    print(f"\nGenerated: {html_path}")
    print(f"Size: {html_path.stat().st_size / 1024:.0f} KB")
    print(f"\nDeploy: Copy cocot-viewer/ contents to your gh-pages branch or docs/ folder.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate lightweight viewer for GitHub Pages")
    parser.add_argument("--max-samples", type=int, default=DEFAULT_MAX_SAMPLES,
                       help=f"Max samples per model/condition (default: {DEFAULT_MAX_SAMPLES})")
    args = parser.parse_args()

    print(f"Generating cocot-viewer (max {args.max_samples} samples per run)...")
    manifest = build_viewer_data(args.max_samples)
    print("\nGenerating HTML...")
    generate_html(manifest)
