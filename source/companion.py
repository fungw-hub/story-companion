"""Read the Story Shelf release ledger and build portable, offline companions."""
import argparse
import base64
from contextlib import closing
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
TORONTO = ZoneInfo("America/Toronto")


def spool():
    if os.environ.get("SCENEDESK_DATA"):
        return Path(os.environ["SCENEDESK_DATA"]).expanduser().resolve()
    if os.environ.get("STORY_DESK"):
        return Path(os.environ["STORY_DESK"]).expanduser().resolve() / "private"
    for parent in HERE.parents:
        candidate = parent / "StoryDayDesk/private"
        if (candidate / "releases.sqlite3").is_file():
            return candidate
    roots = list((Path.home() / ".codex/.chatgpt-projects").glob("*/StoryDayDesk/private/releases.sqlite3"))
    return roots[0].parent if len(roots) == 1 else None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def ledger(root):
    db = sqlite3.connect((root / "releases.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=3)
    db.row_factory = sqlite3.Row
    return closing(db)


def dates(root, now):
    if not root or not (root / "releases.sqlite3").is_file():
        return []
    with ledger(root) as db:
        return [r[0] for r in db.execute("select distinct day from releases where sent=1 and due<=? order by day desc", (now,))]


def checked_file(path, expected):
    if path.is_file():
        data = path.read_bytes()
        if digest(data) == expected:
            return data
    return None


def normalized(text):
    return " ".join(text.split())


def anchor(text, row, key):
    quote = normalized(row.get(key, ""))
    count = row.get(key + "_occurrence", 1)
    if not quote or type(count) is not int or count < 1:
        return None
    pos = -1
    for _ in range(count):
        pos = text.find(quote, pos + 1)
        if pos < 0:
            return None
    return {"text": quote, "occurrence": count}


def links(audit, rows, texts):
    result = []
    for source, slot in rows.items():
        for pair in audit.get("entries", {}).get(source, {}).get("pairs", []):
            dest = pair.get("reply_entry", source)
            if dest not in rows:
                continue
            cue = anchor(texts[source], pair, "cue")
            answer = anchor(texts[dest], pair, "reply")
            if cue and answer:
                result.append({"from": slot, "to": rows[dest], "speaker": pair["speaker"],
                               "responder": pair["responder"], "cue": cue, "answer": answer})
    return result


def visible_cues(audit, rows, texts):
    cues = []
    seen = set()
    for source, slot in rows.items():
        for pair in audit.get("entries", {}).get(source, {}).get("pairs", []):
            cue = anchor(texts[source], pair, "cue")
            if cue:
                key = (slot, pair["speaker"], cue["text"], cue["occurrence"])
                if key not in seen:
                    seen.add(key)
                    cues.append({"from": slot, "speaker": pair["speaker"], "cue": cue})
    return cues


def illustrations(root, day, slots):
    art = root / day / "illustrations"
    receipts = art / "published.json"
    plan_path = art / "plan.json"
    if not receipts.is_file() or not plan_path.is_file():
        return []
    plans = {img["number"]: img["panels"] for img in load(plan_path)["images"]}
    stamp = date.fromisoformat(day)
    month = stamp.strftime("%B")
    custom_root = os.environ.get("SCENEDESK_PICTURES_ROOT")
    directory = Path(custom_root) / month / f"{month} {stamp.day}" / "images" if custom_root else None
    result = []
    for photo in load(receipts).values():
        number = photo["number"]
        panels = [p["slot"] for p in photo["panels"]]
        if not panels or panels != [p["slot"] for p in plans.get(number, [])] or not set(panels) <= slots:
            continue
        filename = photo["filename"]
        if Path(filename).name != filename:
            continue
        image = checked_file(directory / filename, photo["sha256"]) if directory else None
        if image is None:
            # The published copy may have been moved. Require its published checksum for recovery.
            records = list(art.glob(f"*/image-{number:03}.json"))
            if len(records) == 1:
                src = Path(load(records[0])["path"]).resolve()
                if art.resolve() in src.parents:
                    image = checked_file(src, photo["sha256"])
        if image is None:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "published.png", Path(tmp) / "preview.jpg"
            src.write_bytes(image)
            subprocess.run(["/usr/bin/sips", "-Z", "760", "-s", "format", "jpeg", "-s", "formatOptions", "68",
                            str(src), "--out", str(dst)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            uri = "data:image/jpeg;base64," + base64.b64encode(dst.read_bytes()).decode()
        result.append({"id": number, "slots": panels, "image": uri, "label": f"Illustration {number}"})
    return sorted(result, key=lambda x: x["id"])


def pdf_texts(paths):
    helper = Path(os.environ.get("COMPANION_EXECUTABLE", HERE.parent / "Helpers/NotebookText"))
    if not helper.is_file():
        raise ValueError("Open the Mac app to read the released PDFs.")
    output = subprocess.check_output([str(helper), "--pdf-texts"], input=json.dumps([str(p) for p in paths]).encode(),
                                     stderr=subprocess.PIPE)
    return json.loads(output)


def read_day(root, day, now, selected=None, include_images=True):
    date.fromisoformat(day)
    with ledger(root) as db:
        enrolled = list(db.execute("select * from releases where day=? and sent=1 and due<=? order by slot", (day, now)))
    if selected is not None:
        enrolled = [r for r in enrolled if r["slot"] in selected]
        if len(enrolled) != len(selected):
            raise ValueError("One or more selected entries are unavailable.")
    if not enrolled:
        raise ValueError("No entries have been released for this day.")
    folder = root / day
    handoff = folder / "handoff"
    manifest = handoff / "manifest.json"
    review = load(folder / "final-review.json") if (folder / "final-review.json").is_file() else {}
    verified = checked_file(manifest, review.get("handoff_sha256")) if review.get("status") == "passed" else None
    meta = json.loads(verified) if verified else {}
    by_id = {e["id"]: e for e in meta.get("sections", []) + meta.get("diaries", [])}
    entries, rows, texts, pdfs = [], {}, {}, []
    for row in enrolled:
        pdf = Path(row["target"])
        source = Path(row["source"]).resolve()
        if folder.resolve() in source.parents and checked_file(source, row["digest"]) is not None:
            pdf = source
        elif checked_file(pdf, row["digest"]) is None:
            raise ValueError(f"Could not verify the released PDF for entry {row['slot']}.")
        pdfs.append(pdf)
    for row, body in zip(enrolled, pdf_texts(pdfs)):
        e = by_id.get(row["id"], {})
        text = body.strip()
        if not text:
            raise ValueError(f"Entry {row['slot']} has no selectable text.")
        slot = row["slot"]
        rows[row["id"]] = slot
        texts[row["id"]] = normalized(text)
        when = datetime.fromtimestamp(row["due"], TORONTO)
        entries.append({"slot": slot, "writer": e.get("narrator") or "Notebook", "time": when.strftime("%H:%M"),
                        "text": text})
    audit = folder / "reply-review.json"
    audit_data = checked_file(audit, review.get("reply_review_sha256")) if verified else None
    checked = json.loads(audit_data) if audit_data else {}
    pairs = links(checked, rows, texts)
    return {"title": "The day’s notebooks", "day": day, "entries": entries, "pairs": pairs,
            "cues": visible_cues(checked, rows, texts),
            "images": illustrations(root, day, set(rows.values())) if include_images else []}


def subset(data, slots):
    return {**data, "entries": [e for e in data["entries"] if e["slot"] in slots],
            "pairs": [p for p in data["pairs"] if p["from"] in slots and p["to"] in slots],
            "cues": [c for c in data.get("cues", []) if c["from"] in slots],
            "images": [i for i in data["images"] if i["slots"] and set(i["slots"]) <= slots]}


def selected_edition(root, files, now):
    if not root:
        raise ValueError("Connect Story Shelf to export its released PDFs.")
    files = {Path(f).expanduser().resolve() for f in files}
    with ledger(root) as db:
        rows = [r for r in db.execute("select day,slot,target,digest from releases where sent=1 and due<=?", (now,))
                if Path(r["target"]).resolve() in files]
    if len(rows) != len(files) or not rows or len({r["day"] for r in rows}) != 1:
        raise ValueError("Select released reading-folder PDFs from one story day.")
    if any(checked_file(Path(r["target"]), r["digest"]) is None for r in rows):
        raise ValueError("A selected PDF differs from the enrolled copy.")
    return read_day(root, rows[0]["day"], now, {r["slot"] for r in rows})


def html(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return (HERE / "reader.html").read_text().replace("__EDITION_DATA__", payload)


def write_export(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(html(data))
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink()
            raise
    try:
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["live", "export", "watch", "art"])
    p.add_argument("--day", default="latest")
    p.add_argument("--through", type=int)
    p.add_argument("--output", type=Path)
    p.add_argument("files", nargs="*")
    args = p.parse_intermixed_args()
    root, now = spool(), time.time()
    available = dates(root, now)
    day = available[0] if args.day == "latest" and available else args.day
    if args.mode == "art":
        if day not in available:
            raise ValueError("This day has no released entries.")
        with ledger(root) as db:
            slots = {r[0] for r in db.execute(
                "select slot from releases where day=? and sent=1 and due<=?", (day, now))}
        print(json.dumps(illustrations(root, day, slots)))
        return
    if args.mode == "watch":
        paths = []
        signature = [args.day, available]
        if root:
            paths = [root, root / "releases.sqlite3", root / "releases.sqlite3-wal"]
            if day in available:
                paths += [root / day, root / day / "illustrations"]
                with ledger(root) as db:
                    signature.append([tuple(r) for r in db.execute(
                        "select slot,digest,due from releases where day=? and sent=1 and due<=? order by slot", (day, now))])
                for name in ("illustrations/published.json", "final-review.json"):
                    file = root / day / name
                    signature.append(file.stat().st_mtime_ns if file.exists() else 0)
        print(json.dumps({"paths": [str(p) for p in paths if p.exists()], "version": digest(json.dumps(signature).encode())}))
        return
    if args.files:
        data = selected_edition(root, args.files, now)
    elif day == "demo" or (day == "latest" and not available):
        data = load(HERE / "demo.json")
    else:
        if day not in available:
            raise ValueError("This day has no released entries.")
        data = read_day(root, day, now, include_images=args.mode != "live")
    if args.mode == "export":
        if args.output is None:
            raise ValueError("Choose an output HTML file.")
        if args.through is not None:
            data = subset(data, {e["slot"] for e in data["entries"] if e["slot"] <= args.through})
        if not data["entries"]:
            raise ValueError("Choose at least one released entry to export.")
        write_export(args.output, data)
    else:
        print(json.dumps({"edition": data, "days": available, "selection": args.day}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
