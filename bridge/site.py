"""Step 5 of the pipeline: cards in, one static page out. No server, no framework."""
from __future__ import annotations

import datetime
import json
import shutil
import re
from pathlib import Path

from .cards import GROUPS

ROOT = Path(__file__).resolve().parent.parent
SEOUL = datetime.timezone(datetime.timedelta(hours=9))  # the published date is the date in Seoul, wherever this runs
PROGRAM_LABELS = {"undergraduate": "Undergraduate", "masters": "Master's", "phd": "PhD", "integrated": "Integrated MS-PhD"}
HIDDEN = {"wrong", "not_on_page"}  # a card the second reader rejected is never published


AUDIENCE = {"학부": "Undergraduate", "대학원": "Graduate", "학부&대학원": "All students"}
# A department that files notices by kind instead: shown as a label, and offered to every audience.
CATEGORY = {"공통": "General", "홍보": "Promotion", "장학": "Scholarship", "안전교육": "Safety training",
            "전문연구요원": "Technical research personnel", "공모전/홍보": "Contests and promotion", "학사": "Academic",
            "채용": "Recruitment", "진학/취업": "Graduate school and jobs"}


def _notices(department: str, card_ids: set) -> list[dict]:
    """Notices with their English title and the cards their title is tied to."""
    data, folder = ROOT / "data" / department, ROOT / "sources" / department
    if not (data / "notices.json").exists():
        return []
    links = json.loads((folder / "notice_links.json").read_text(encoding="utf-8")) if (folder / "notice_links.json").exists() else []
    out = []
    for n in json.loads((data / "notices.json").read_text(encoding="utf-8")):
        tied = next((rule["cards"] for rule in links if re.search(rule["pattern"], n["title_ko"])), [])
        brief_file = data / "briefs" / f"{n['id']}.json"
        brief = json.loads(brief_file.read_text(encoding="utf-8")) if brief_file.exists() else None
        out.append({"id": n["id"], "date": n["date"], "url": n["url"], "title_ko": n["title_ko"], "brief": brief,
                    "title_en": (brief or {}).get("title_en", ""),
                    # a board word this file does not know is offered to every audience, so it can never hide a notice
                    "audience": AUDIENCE.get(n["audience_ko"], "All students"),
                    "category": {"en": CATEGORY[n["audience_ko"]], "ko": n["audience_ko"]} if n["audience_ko"] in CATEGORY else None,
                    "edited": bool(n.get("title_history")), "cards": [c for c in tied if c in card_ids]})
    return out


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _pairs(template: str) -> dict:
    """The site's own wording, English to Korean. Stops the build if the two languages are out of step."""
    pairs = json.loads((Path(__file__).parent / "text.json").read_text(encoding="utf-8"))["pairs"]
    used = {json.loads('"' + m + '"') for m in re.findall(r'\b[BL]\(\s*"((?:[^"\\]|\\.)*)"', template)}
    missing = sorted(used - {k for k, v in pairs.items() if v.strip()})
    unused = sorted(set(pairs) - used)
    if missing or unused:
        raise SystemExit("bridge/text.json and the page are out of step.\n"
                         + "".join(f"  no Korean for: {k}\n" for k in missing) + "".join(f"  no longer used: {k}\n" for k in unused))
    return pairs


def _both_languages(value, where: str) -> None:
    """In hand-written notes, anything with an English line must have a Korean line."""
    if isinstance(value, dict):
        if "en" in value and not str(value.get("ko", "")).strip():
            raise SystemExit(f"{where}: an English line has no Korean line: {value['en']}")
        for key, inner in value.items():
            _both_languages(inner, f"{where}.{key}")
    elif isinstance(value, list):
        for i, inner in enumerate(value):
            _both_languages(inner, f"{where}[{i}]")


def build() -> Path:
    departments, pilots, calendars = {}, {}, {}
    # The department marked "main" in its config comes first: the page opens on it, and the Background page is about it.
    configs = [(f, json.loads(f.read_text(encoding="utf-8"))) for f in (ROOT / "sources").glob("*/config.json")]
    for config_file, config in sorted(configs, key=lambda item: (not item[1].get("main"), item[0].parent.name)):
        name = config_file.parent.name
        cards_file = ROOT / "data" / name / "cards.json"
        if not cards_file.exists():
            # Notices only: no requirements have been written for this department, so it never becomes the site's
            # department. It is offered on the Notices page, marked as a pilot.
            if config.get("pilot"):
                pilots[name] = {"name": config["department"], "name_ko": config.get("department_ko", ""),
                                "notices": _notices(name, set()), "board": config.get("board", {})}
            continue
        cards = [c for c in json.loads(cards_file.read_text(encoding="utf-8")) if c.get("check") not in HIDDEN]
        notices = _notices(name, {c["id"] for c in cards})
        audit = _json(ROOT / "data" / name / "audit.json")  # the second reading (tools/audit.py)
        for c in cards:
            read = (audit or {}).get("cards", {}).get(c["id"])
            c["audit"] = {"status": read["status"], "reason": read["reason"], "date": audit["audited_on"]} if read else None
        departments[name] = {
            "name": config["department"], "name_ko": config.get("department_ko", ""), "short": config.get("short", ""),
            "programs": config["programs"],
            "default_program": config.get("default_program", config["programs"][0]),
            "headline_cards": config.get("headline_cards", {}),  # the one fact shown on each program's homepage column
            "assistant": config.get("assistant"),  # where to read attachments and images this site did not translate
            "repository": config.get("repository", ""),
            # the "Why and how" page: board counts (tools/evidence.py) and hand-checked facts
            "evidence": _json(ROOT / "data" / name / "evidence.json"),
            "evidence_notes": _json(config_file.parent / "evidence_notes.json"),
            # the second reading of this department's notices (out/second_read_notices.py): counts only
            "notice_reading": (lambda r: r and {k: r[k] for k in ("date", "read", "agreed", "corrected", "noted")})(_json(ROOT / "data" / name / "notice_reading.json")),
            "reread": bool(audit),  # False: cards written from the sources and checked by code only
            "read_on": config.get("read_on", ""),
            "audit": audit and {k: audit.get(k) for k in ("audited_on", "decoys", "cards_first_reading", "notices", "notices_after")},
            "sources": {f["file"]: {k: f[k] for k in ("name", "url", "series", "entry_year") if k in f} for f in config["files"]},
            "cards": cards, "notices": notices, "board": config.get("board", {}),
        }
        # Deadlines as a calendar file students can subscribe to (bridge/deadlines.py). Dates come from the Korean by code.
        if config.get("site") and notices:
            from . import deadlines
            text, count = deadlines.build(name, config.get("short") or name, config["site"])
            calendars[f"{name.lower()}.ics"] = text
            departments[name]["calendar"] = dict(count, file=f"{name.lower()}.ics")
    template = (Path(__file__).parent / "site_template.html").read_text(encoding="utf-8")
    for name, department in departments.items():
        _both_languages(department["evidence_notes"], f"sources/{name}/evidence_notes.json")
    context = _json(ROOT / "sources" / "context.json")  # what the university has said and done this year, with its sources
    _both_languages(context, "sources/context.json")
    data = {"departments": departments, "pilots": pilots, "survey": _json(ROOT / "data" / "survey.json"), "context": context, "groups": GROUPS, "program_labels": PROGRAM_LABELS, "text": _pairs(template),
            "built": datetime.datetime.now(SEOUL).date().isoformat()}
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    (site / "index.html").write_text(template.replace("__DATA__", payload), encoding="utf-8")
    (site / "cards.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for file, text in calendars.items():
        (site / file).write_bytes(text.encode("utf-8"))  # bytes, so the CRLF line ends the format requires are kept
    if (ROOT / "presentation").is_dir():  # the booth slides, served as they are at presentation/
        shutil.copytree(ROOT / "presentation", site / "presentation", dirs_exist_ok=True)
    return site / "index.html"
