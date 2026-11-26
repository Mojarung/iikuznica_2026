import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import uuid
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from pypdfium2 import PdfDocument, raw

from app.knowledge.catalog import MANUALS, VISUALLY_VERIFIED, applicable_engines, reviewed_passages
from app.knowledge.embeddings import MODEL_REVISION
from app.knowledge.scope_regions import scoped_procedures, shared_procedures, shared_table_fields

EXTRACTOR = "pdfium-lines-v16"
PREPARED = Path(os.getenv("PREPARED_PATH", "prepared"))
HEADING_LETTERS = re.compile(r"[а-яa-zё]", re.I)
CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\u00ad]")
DASH = str.maketrans({"\uf02d": "–", "\uf0b7": "•", "\u00a0": " "})
MODEL_LABEL = r"[А-ЯЁA-Z]{2,6}[-–—]\d[А-ЯЁA-Z0-9.-]*"
MODEL_COLUMNS = re.compile(rf"{MODEL_LABEL}(?:\s+{MODEL_LABEL})+")
TABLE_NUMBER = re.compile(r"таблица\s+\d+[\d.]*", re.I)
TABLE_VALUE = re.compile(r"[−-]?\d+(?:[.,]\d+)?(?:\s*[–—…±-]\s*\d+(?:[.,]\d+)?)?")
NUMBERED_GENERAL_SECTION = re.compile(
    r"^\d+(?:\.\d+)+\s+(?:общие\s+(?:положения|технические\s+требования)|"
    r"основные\s+технические\s+характеристики)\b", re.I,
)


def sha256_file(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def archived_path(prepared, digest):
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ValueError("Invalid PDF fingerprint")
    return prepared / "originals" / f"{digest}.pdf"


def archive_original(folder, prepared, entry):
    digest = entry["sha256"]
    target = archived_path(prepared, digest)
    if target.is_file() and sha256_file(target) == digest:
        return target
    source = folder / MANUALS[entry["manual_id"]].filename
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{uuid.uuid4().hex}.pdf"
    try:
        shutil.copyfile(source, temporary)
        if sha256_file(temporary) != digest:
            raise ValueError(f"PDF fingerprint changed during preparation: {entry['manual_id']}")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def metadata_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def review_metadata(manual_id, digest):
    return [[page, asdict(passage)] for page, passage in reviewed_passages(manual_id)
            if passage.digest == digest]


def compact(text):
    return re.sub(r"\s+", " ", CONTROL.sub("", text.translate(DASH))).strip()


def upper_heading(text):
    return 8 <= len(text) <= 115 and text.isupper() and len(HEADING_LETTERS.findall(text)) >= 7


def bbox_union(boxes):
    if not boxes:
        return None
    return [round(v, 5) for v in (
        max(0, min(box[0] for box in boxes)), max(0, min(box[1] for box in boxes)),
        min(1, max(box[2] for box in boxes)), min(1, max(box[3] for box in boxes)),
    )]


def raw_pdf_lines(page):
    width, height = page.get_size()
    with closing(page.get_textpage()) as text_page:
        text, boxes = [], []
        for index in range(text_page.count_chars()):
            value = raw.FPDFText_GetUnicode(text_page, index)
            if not value:
                continue
            char = chr(value) if value <= 0x10ffff else "�"
            if char in "\r\n":
                if line := compact("".join(text)):
                    yield line, bbox_union(boxes)
                text, boxes = [], []
                continue
            text.append(char)
            if not char.isspace():
                left, bottom, right, top = text_page.get_charbox(index)
                if right > left and top > bottom:
                    boxes.append((left / width, 1 - top / height, right / width, 1 - bottom / height))
        if line := compact("".join(text)):
            yield line, bbox_union(boxes)


def pdf_lines(page):
    previous = None
    for line, box in raw_pdf_lines(page):
        if line == "2" and previous and re.search(r"\bкгс\s*/\s*см$", previous[0], re.I):
            # The PDF text layer can put the raised exponent on its own line.
            previous = previous[0] + "²", bbox_union([bounds for bounds in (previous[1], box) if bounds])
        elif not line.isdecimal():
            if previous:
                yield previous
            previous = line, box
    if previous:
        yield previous


def ocr_lines(page):
    tesseract = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if not tesseract:
        return []
    with closing(page.render(scale=2.6)) as bitmap:
        image = bitmap.to_pil()
        width, height = image.size
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
    result = subprocess.run([tesseract, "stdin", "stdout", "-l", "rus+eng", "tsv"],
                            input=buffer.getvalue(), capture_output=True, timeout=45, check=True)
    groups = {}
    for word in csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t"):
        if word["level"] != "5" or not word["text"].strip():
            continue
        left, top, w, h = (int(word[key]) for key in ("left", "top", "width", "height"))
        key = tuple(word[field] for field in ("block_num", "par_num", "line_num"))
        groups.setdefault(key, []).append(
            (word["text"], (left / width, top / height, (left + w) / width, (top + h) / height))
        )
    return [(" ".join(word for word, _ in words), bbox_union([box for _, box in words]))
            for words in groups.values()]


def evidence(manual, number, digest, section, scope, window, slug):
    key = f"{EXTRACTOR}:{manual.id}:{digest}:{number}:{slug}"
    return {
        "source_id": str(uuid.uuid5(uuid.NAMESPACE_URL, key)),
        "manual_id": manual.id, "manual": manual.designation, "revision": manual.revision,
        "source_sha256": digest,
        "pdf_page": number, "engine_scope": scope, "section": section or manual.title,
        "text": "\n".join(line for line, _ in window),
        "bbox": bbox_union([box for _, box in window if box]),
        "verified": False, "quality": "text_layer",
    }


def reviewed_evidence(manual, number, digest, lines, proof=None):
    proof = proof or VISUALLY_VERIFIED.get((manual.id, number))
    if proof is None or proof.digest != digest:
        return None
    start = next((index for index, (line, _) in enumerate(lines) if proof.start in line.casefold()), None)
    if start is None:
        return None
    end = next((index for index in range(start, len(lines)) if proof.end in lines[index][0].casefold()), None)
    if end is None:
        return None
    hit = evidence(manual, number, digest, proof.section, list(proof.engine_scope or manual.engines), lines[start:end + 1],
                   f"reviewed-{metadata_digest(asdict(proof))}")
    if proof.transcription:
        hit["text"] = proof.transcription
    return hit | {"verified": True, "quality": "image_verified", "answer_text": proof.answer,
                  "fault_code": proof.fault_code, "topics": list(proof.topics),
                  "norm": asdict(proof.norm) if proof.norm else None,
                  "quoted_lines": [start + 1, end + 1], "bbox": proof.bbox or hit["bbox"]}


def page_fragments(manual, page, number, digest, section="", use_ocr=False):
    lines = list(pdf_lines(page))
    letters = sum(len(HEADING_LETTERS.findall(line)) for line, _ in lines)
    quality = "text"
    if letters <= 100:
        if use_ocr:
            try:
                recognized = ocr_lines(page)
                if sum(len(HEADING_LETTERS.findall(line)) for line, _ in recognized) > letters:
                    lines, quality = recognized, "ocr_review"
            except (OSError, subprocess.SubprocessError, UnicodeError):
                quality = "ocr_failed"
        if quality != "ocr_review":
            short_reason = "blank" if not lines and not next(page.get_objects(), None) else "short_text_review"
            return [], {"status": "excluded", "reason": quality if quality == "ocr_failed" else short_reason,
                        "letters": letters, "section": section}

    sections = []
    pending = []
    for line, box in lines:
        if manual.id == "zmz-4090-re-rk" and number == 25 and pending and line.startswith((
            "Датчик давления и температуры", "Датчик синхронизации",
        )):
            sections.append((section, pending))
            pending = []
        # A row of model labels may scope a table, but not the next numbered general section.
        if upper_heading(line) or (MODEL_COLUMNS.fullmatch(section) and NUMBERED_GENERAL_SECTION.match(line)):
            if pending:
                sections.append((section, pending))
                pending = []
                if section and all(upper_heading(heading) for heading, _ in sections[-1][1]):
                    # PDF headings often span several adjacent lines.
                    previous_section, previous_lines = sections.pop()
                    section = f"{previous_section} {line}"
                    pending.extend(previous_lines)
                else:
                    section = line
            else:
                section = line
        pending.append((line, box))
    if pending:
        sections.append((section, pending))

    fragments = []
    for title, rows in sections:
        for start in range(0, len(rows), 18):
            window = rows[start:start + 24]
            tail = rows[start + 24:]
            # A short final column may disappear under the normal text-length threshold.
            # Keep it with the model labels so it can never be read without the table context.
            model_count = sum(bool(re.fullmatch(MODEL_LABEL, line)) for line, _ in window)
            final_column = (2 <= len(tail) == model_count <= 8
                            and any(TABLE_NUMBER.fullmatch(line) for line, _ in window)
                            and all(TABLE_VALUE.fullmatch(line) for line, _ in tail))
            if final_column:
                window += tail
            text = "\n".join(line for line, _ in window)
            if len(text) < 110:
                continue
            scope = applicable_engines(manual, f"{title}\n{text}", number)
            if not scope:
                continue
            # Explicit model comparisons in tables or figures require a manual applicability check.
            if quality == "ocr_review":
                continue
            fragments.append(evidence(manual, number, digest, title, scope, window, len(fragments)))
            if final_column:
                break
    if quality == "text":
        regions = [(title, rows, list(manual.engines), conditional)
                   for title, rows, conditional in shared_procedures(manual, number, digest, lines)]
        regions.extend((title, rows, scope, []) for title, rows, scope in scoped_procedures(manual, number, digest, lines))
        for title, rows, scope, conditional_scope in regions:
            for start in range(0, len(rows), 18):
                window = rows[start:start + 24]
                # A final overlap alone contributes no new evidence.
                if start and len(window) <= 6:
                    break
                fragment = evidence(manual, number, digest, title, scope, window, f"reviewed-scope-{title}-{start}")
                if conditional_scope:
                    fragment["conditional_engine_scope"] = conditional_scope
                if table_fields := shared_table_fields(manual, number, digest, title):
                    fragment["table_shared_fields"] = table_fields
                fragments.append(fragment)
        for page_number, proof in reviewed_passages(manual.id):
            if page_number == number and (reviewed := reviewed_evidence(manual, number, digest, lines, proof)):
                fragments.append(reviewed)
    status = {"status": "indexed" if fragments else "excluded", "letters": letters, "section": section}
    if not fragments:
        status["reason"] = "ocr_needs_visual_review" if quality == "ocr_review" else "applicability_or_layout_review"
    return fragments, status


def catalog(folder):
    return [{
        "manual_id": manual.id, "file": manual.filename,
        "sha256": sha256_file(folder / manual.filename),
        "pages": manual.pages, "designation": manual.designation, "title": manual.title,
        "revision": manual.revision, "engines": list(manual.engines),
    } for manual in MANUALS.values()]


def corpus_version(entries):
    ordered = sorted(entries, key=lambda entry: entry["manual_id"])
    return metadata_digest({
        "extractor": EXTRACTOR,
        "embedding": MODEL_REVISION,
        "manuals": [{**entry, "reviewed": review_metadata(entry["manual_id"], entry["sha256"])}
                    for entry in ordered],
    })[:24]


def write_manual(folder, output, entry, *, use_ocr=True):
    manual = MANUALS[entry["manual_id"]]
    source = archive_original(folder, output.parent, entry)
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{manual.id}.jsonl"
    temp = output / f".{manual.id}-{uuid.uuid4().hex}.tmp"
    section = ""
    try:
        with PdfDocument(source) as document, temp.open("w", encoding="utf-8", newline="\n") as file:
            if len(document) != manual.pages:
                raise ValueError(f"{manual.id}: expected {manual.pages} pages, got {len(document)}")
            for number in range(1, len(document) + 1):
                with closing(document[number - 1]) as page:
                    fragments, status = page_fragments(manual, page, number, entry["sha256"], section, use_ocr)
                section = status["section"]
                row = {"manual_id": manual.id, "pdf_page": number, **status, "fragments": fragments}
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def prepared_manifest(folder, destination=PREPARED):
    entries = catalog(folder)
    version = corpus_version(entries)
    return version, destination / version, entries


def read_rows(path):
    with path.open(encoding="utf-8") as file:
        for line in file:
            yield json.loads(line)


def verify(output, entries):
    reasons = {}
    total, indexed = 0, 0
    ids = set()
    for entry in entries:
        pages = list(read_rows(output / f"{entry['manual_id']}.jsonl"))
        if [page["pdf_page"] for page in pages] != list(range(1, entry["pages"] + 1)):
            raise ValueError(f"{entry['manual_id']}: page manifest has gaps or duplicates")
        for row in pages:
            total += 1
            if row["status"] == "indexed":
                indexed += 1
            else:
                locations = reasons.setdefault(row["reason"], [])
                locations.append(f"{row['manual_id']}:{row['pdf_page']}")
            for fragment in row["fragments"]:
                source_id = fragment["source_id"]
                if source_id in ids:
                    raise ValueError(f"duplicate fragment ID: {source_id}")
                ids.add(source_id)
    return {"total_pages": total, "indexed_pages": indexed, "fragments": len(ids), "excluded": reasons}


def main():
    cli = argparse.ArgumentParser(description="Prepare original manual evidence for indexing")
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--no-ocr", action="store_true")
    cli.add_argument("--materials", type=Path, default=Path(os.getenv("MANUALS_PATH", "materials")))
    cli.add_argument("--output", type=Path, default=PREPARED)
    args = cli.parse_args()
    version, output, entries = prepared_manifest(args.materials, args.output)
    for entry in entries:
        if not args.verify or not (output / f"{entry['manual_id']}.jsonl").is_file():
            write_manual(args.materials, output, entry, use_ocr=not args.no_ocr)
        else:
            archive_original(args.materials, args.output, entry)
    stats = verify(output, entries)
    manifest = {"version": version, "extractor": EXTRACTOR, "manuals": entries, **stats}
    temporary = output / f".{uuid.uuid4().hex}.json"
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(output / "manifest.json")
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
