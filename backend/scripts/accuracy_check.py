"""Measure real exact-match accuracy against known correct answers (ground truth).

Keep your real answers file OUTSIDE the git folder, e.g. D:\\Apsis\\samples\\answers.json.
See scripts/answers.example.json for the format.

Usage (from the backend folder, virtual environment active):
    # 1) Create a starter answers.json with every image in your folder:
    python scripts\\accuracy_check.py "D:\\Apsis\\samples" --init

    # 2) Fill in the true values in D:\\Apsis\\samples\\answers.json, then run:
    python scripts\\accuracy_check.py "D:\\Apsis\\samples"

    # Optional: custom answers path, or print mismatched values locally (dummy cards only):
    python scripts\\accuracy_check.py "D:\\Apsis\\samples" --answers my_answers.json --show-mismatches

By default this prints only field NAMES and accuracy percentages, never personal values.
"""
import argparse
import json
import pathlib
import re
import sys
import time
from collections import defaultdict

import cv2

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def norm_field(key: str, v) -> str:
    s = norm(v)
    if key in ("pan_number", "licence_number", "pincode"):
        return re.sub(r"[\s\-]", "", s)
    if key in ("aadhaar_number", "vid"):
        # Compare masked trailing digits so 'XXXX XXXX 1234' matches '1234' or 'xxxx xxxx 1234'.
        digits = re.sub(r"\D", "", s)
        return digits[-4:] if len(digits) >= 4 else s
    if key in ("dob", "issue_date", "valid_till_non_transport", "valid_till_transport"):
        return s.replace("-", "/")
    return s


def default_scanner(img_path: pathlib.Path, back_path: pathlib.Path | None = None) -> tuple[dict, float]:
    from app import imaging, scan  # imported late so --init / --help skip loading PaddleOCR

    data = img_path.read_bytes()
    images = imaging.load_images(data, None)
    t0 = time.perf_counter()
    if back_path is not None:
        back_images = imaging.load_images(back_path.read_bytes(), None)
        res = scan.scan_pair(images, back_images)
    else:
        res = scan.scan_images(images)
    return res, time.perf_counter() - t0


def init_answers(folder: pathlib.Path, answers_path: pathlib.Path) -> int:
    if answers_path.exists():
        print(f"Already exists: {answers_path} (remove it first if you want to recreate it).")
        return 2
    files = sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT)
    if not files:
        print(f"No images found in {folder}.")
        return 2
    template = {
        name: {
            "document_type": "aadhaar | pan | driving_licence",
            "fields": {},
        }
        for name in files
    }
    answers_path.write_text(json.dumps(template, indent=2), encoding="utf-8")
    print(f"Wrote starter file with {len(files)} image(s): {answers_path}")
    print("Fill in document_type and fields for each card, then re-run without --init.")
    return 0


def evaluate(
    folder: pathlib.Path,
    answers: dict,
    scanner=default_scanner,
    show_mismatches: bool = False,
) -> dict:
    per_field: dict[str, dict[str, int]] = defaultdict(lambda: {"correct": 0, "total": 0})
    type_ok = 0
    type_total = 0
    all_correct = 0
    all_total = 0
    times: list[float] = []
    rows_out: list[str] = []

    for idx, (filename, expected) in enumerate(answers.items(), 1):
        img_path = folder / filename
        if not img_path.exists():
            rows_out.append(f"#{idx:<4}MISSING FILE  ({filename})")
            continue
        back_name = expected.get("back_file")
        back_path = (folder / back_name) if back_name else None
        if back_path is not None and not back_path.exists():
            rows_out.append(f"#{idx:<4}MISSING BACK  ({back_name})")
            continue

        try:
            res, secs = scanner(img_path, back_path)
        except Exception as e:
            rows_out.append(f"#{idx:<4}CRASH {type(e).__name__}")
            continue
        times.append(secs)

        exp_type = norm(expected.get("document_type"))
        got_type = norm(res.get("document_type"))
        type_match = True
        if exp_type and "|" not in exp_type:
            type_total += 1
            type_match = got_type == exp_type
            if type_match:
                type_ok += 1

        exp_fields = expected.get("fields") or {}
        got_fields = res.get("fields") or {}
        card_ok = 0
        card_tot = 0
        wrong_names: list[str] = []
        wrong_details: list[str] = []

        for key, want in exp_fields.items():
            if not str(want or "").strip():
                continue
            card_tot += 1
            all_total += 1
            per_field[key]["total"] += 1
            got = got_fields.get(key, "")
            if norm_field(key, got) == norm_field(key, want):
                card_ok += 1
                all_correct += 1
                per_field[key]["correct"] += 1
            else:
                wrong_names.append(key)
                if show_mismatches:
                    wrong_details.append(f"{key}: got={got!r} want={want!r}")

        note = ", ".join(wrong_names) if wrong_names else "all exact"
        if not type_match:
            note = f"type={got_type} (want {exp_type})" + (f"; {note}" if wrong_names else "")
        rows_out.append(f"#{idx:<4}{f'{card_ok}/{card_tot}':<10}{secs:<7.2f}{res.get('source', '?'):<7}{note}")
        if show_mismatches:
            for d in wrong_details:
                rows_out.append(f"      -> {d}")

    return {
        "rows": rows_out,
        "per_field": dict(per_field),
        "type_ok": type_ok,
        "type_total": type_total,
        "all_correct": all_correct,
        "all_total": all_total,
        "avg_secs": (sum(times) / len(times)) if times else 0.0,
    }


def main(argv=None, scanner=default_scanner) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="folder containing the sample card images")
    ap.add_argument("--answers", help="path to answers.json (default: <folder>/answers.json)")
    ap.add_argument("--init", action="store_true", help="create a starter answers.json listing folder images")
    ap.add_argument("--show-mismatches", action="store_true", help="print expected vs got values (dummy cards only)")
    args = ap.parse_args(argv)

    folder = pathlib.Path(args.folder)
    if not folder.is_dir():
        print(f"Folder not found: {folder}")
        return 2
    answers_path = pathlib.Path(args.answers) if args.answers else (folder / "answers.json")

    if args.init:
        return init_answers(folder, answers_path)
    if not answers_path.is_file():
        print(f"Answers file not found: {answers_path}")
        print(f"Run with --init first, or copy scripts/answers.example.json to {answers_path}.")
        return 2

    answers = json.loads(answers_path.read_text(encoding="utf-8"))
    report = evaluate(folder, answers, scanner=scanner, show_mismatches=args.show_mismatches)

    print(f"{'card':<5}{'exact':<10}{'secs':<7}{'source':<7}wrong fields")
    for line in report["rows"]:
        print(line)

    print("\nEXACT-MATCH ACCURACY PER FIELD")
    print(f"{'field':<26}{'exact':<12}{'accuracy'}")
    for key in sorted(report["per_field"]):
        stats = report["per_field"][key]
        pct = 100.0 * stats["correct"] / stats["total"] if stats["total"] else 0.0
        print(f"{key:<26}{stats['correct']}/{stats['total']:<10}{pct:>5.1f}%")

    print("\nSUMMARY")
    if report["type_total"]:
        t_pct = 100.0 * report["type_ok"] / report["type_total"]
        print(f"Document type : {report['type_ok']}/{report['type_total']} ({t_pct:.1f}%)")
    if report["all_total"]:
        a_pct = 100.0 * report["all_correct"] / report["all_total"]
        print(f"All fields    : {report['all_correct']}/{report['all_total']} ({a_pct:.1f}%)")
    print(f"Avg scan time : {report['avg_secs']:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
