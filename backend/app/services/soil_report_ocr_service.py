"""Soil laboratory REPORT scanner: text extraction (PDF text layer, or OCR for photos / scanned PDFs) and a rule-based parser.

Design rules
  * Only what the report actually says is extracted. A label that is not in data/soil_report_fields.json is not guessed.
  * Labels for a different quantity (total N, P2O5, K2O ...) are reported as 'not equivalent' and are never mapped.
  * Units are kept as reported. Conversion happens only where it is exact (mmhos/cm -> dS/m, g/kg -> %) or a documented
    convention (mg/kg -> kg/ha x 2.24), and is always flagged for the farmer to confirm.
  * Confidence is the real OCR word confidence of the number (0-1). For a PDF text layer there is no OCR, so confidence is None.
  * Anything doubtful (low OCR confidence, digit repair, missing unit, ambiguous label, ambiguous date) is flagged needs_review.
  * Nothing is returned for values that are not found. There are no defaults."""
from __future__ import annotations

import io
import json
import logging
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from ..config import settings
from . import crop_reco as cr, soil_color as sc

log = logging.getLogger("agriagent.report")
FIELDS_PATH = Path(__file__).resolve().parents[1] / "data" / "soil_report_fields.json"
PARSER_VERSION = "soil-report-parser-1.0"
OCR_TIMEOUT_S = 45
MAX_RENDER_SIDE = 3200


class ReportRejected(ValueError):
    """The upload is not an acceptable report (type, size, pages, corrupt, encrypted). The message is safe to show."""


class OcrUnavailable(RuntimeError):
    """OCR is needed (photo or scanned PDF) but no OCR engine is installed / enabled."""


class OcrFailed(RuntimeError):
    pass


@lru_cache
def fields() -> dict:
    return json.loads(FIELDS_PATH.read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------------- OCR engine
def ocr_status() -> dict:
    eng = (settings.soil_ocr_engine or "auto").lower()
    if eng == "none":
        return {"available": False, "engine": None, "reason": "OCR is disabled (SOIL_OCR_ENGINE=none). PDFs with selectable text still work."}
    try:
        import pytesseract
        if settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
        v = str(pytesseract.get_tesseract_version())
        return {"available": True, "engine": "tesseract", "version": v, "reason": None}
    except Exception:
        return {"available": False, "engine": None, "reason": "Tesseract OCR is not installed or not found. Install it (see INSTALL) or set TESSERACT_CMD. PDFs with selectable text still work."}


def _preprocess(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape[:2]
    if max(h, w) < 1800:
        f = 1800 / max(h, w)
        gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    gray = cv2.fastNlMeansDenoising(gray, None, 8, 7, 21)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    # deskew: angle of the dark text pixels
    thr = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    pts = np.column_stack(np.where(thr > 0))
    if len(pts) > 500:
        ang = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))[-1]
        ang = ang - 90 if ang > 45 else ang
        if 0.3 < abs(ang) < 15:
            M = cv2.getRotationMatrix2D((gray.shape[1] / 2, gray.shape[0] / 2), ang, 1.0)
            gray = cv2.warpAffine(gray, M, (gray.shape[1], gray.shape[0]), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return gray


def _ocr_image(img: Image.Image) -> dict:
    st = ocr_status()
    if not st["available"]:
        raise OcrUnavailable(st["reason"])
    import pytesseract
    gray = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2GRAY)
    best = None
    for variant, psm in ((_preprocess(gray), 6), (gray, 4)):
        try:
            d = pytesseract.image_to_data(Image.fromarray(variant), config=f"--oem 3 --psm {psm}", output_type=pytesseract.Output.DICT, timeout=OCR_TIMEOUT_S)
        except RuntimeError:
            raise OcrFailed("OCR took too long on this file. Try a smaller or clearer image.")
        except Exception:
            raise OcrFailed("OCR failed on this file.")
        words = [(t.strip(), float(c), (b, p_, l)) for t, c, b, p_, l in zip(d["text"], d["conf"], d["block_num"], d["par_num"], d["line_num"]) if t.strip() and float(c) >= 0]
        mean = float(np.mean([w[1] for w in words])) if words else 0.0
        if best is None or mean > best[0]:
            best = (mean, words)
        if mean >= 70:
            break
    mean, words = best
    lines: dict = {}
    for t, c, key in words:
        lines.setdefault(key, []).append({"t": t, "c": round(c, 1)})
    out = [{"text": " ".join(w["t"] for w in ws), "words": ws} for _, ws in sorted(lines.items())]
    return {"source": "ocr", "mean_conf": round(mean, 1), "lines": out}


# ------------------------------------------------------------------------------------------- text extraction
def sniff(data: bytes) -> str:
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return "image"
    return "unknown"


def extract(data: bytes) -> dict:
    """Returns {'kind','pages':[{'index','source','mean_conf','lines'}],'engine','page_count'}. Raises ReportRejected / OcrUnavailable / OcrFailed."""
    if not data:
        raise ReportRejected("The file is empty.")
    limit = settings.soil_report_max_mb * 1024 * 1024
    if len(data) > limit:
        raise ReportRejected(f"The report is larger than {settings.soil_report_max_mb} MB.")
    kind = sniff(data)
    if kind == "unknown":
        raise ReportRejected("Unsupported file. Upload a PDF, JPG, PNG or WebP report.")
    pages: list[dict] = []
    if kind == "image":
        try:
            img, _ = sc.decode(data, max_bytes=limit, min_side=200)
        except sc.ImageRejected as e:
            raise ReportRejected(str(e))
        p = _ocr_image(img); p["index"] = 1; pages.append(p)
    else:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
        try:
            reader = PdfReader(io.BytesIO(data), strict=False)
            if reader.is_encrypted:
                raise ReportRejected("The PDF is password-protected. Remove the password and upload it again.")
            n = len(reader.pages)
        except ReportRejected:
            raise
        except (PdfReadError, Exception):
            raise ReportRejected("The PDF could not be read. It may be damaged.")
        if n == 0:
            raise ReportRejected("The PDF has no pages.")
        if n > settings.soil_report_max_pages:
            raise ReportRejected(f"The PDF has {n} pages; the limit is {settings.soil_report_max_pages}.")
        for i in range(n):
            text = ""
            try:
                text = reader.pages[i].extract_text(extraction_mode="layout") or ""
            except Exception:
                try:
                    text = reader.pages[i].extract_text() or ""
                except Exception:
                    text = ""
            if len(text.strip()) >= 40:
                lines = [{"text": ln.strip(), "words": []} for ln in text.splitlines() if ln.strip()]
                pages.append({"index": i + 1, "source": "text_layer", "mean_conf": None, "lines": lines})
                continue
            try:                                              # scanned page: rasterise, then OCR
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(data)
                page = doc[i]
                w, h = page.get_size()
                scale = min(2.6, MAX_RENDER_SIDE / max(w, h))
                pil = page.render(scale=scale).to_pil().convert("RGB")
                doc.close()
            except Exception:
                raise ReportRejected("A page of the PDF could not be rendered for OCR.")
            p = _ocr_image(pil); p["index"] = i + 1; pages.append(p)
    return {"kind": kind, "pages": pages, "engine": "tesseract" if any(p["source"] == "ocr" for p in pages) else None, "page_count": len(pages)}


# ------------------------------------------------------------------------------------------- parsing
_DIGITS = re.compile(r"[0-9OolIiSB]+")
_NUM = re.compile(r"(?<![\w.:/-])([<>]?)((?:\d|[OolI])[\dOolIiSB]*(?:[.,][\dOolIiSB]{1,4})?)(?![\w:/])")
_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)")
_RATING = re.compile(r"\b(very low|low|medium|moderate|high|very high|normal|neutral|sufficient|deficient|optimum|optimal|adequate|acidic|alkaline|saline|slightly acidic|slightly alkaline|non[- ]saline)\b", re.I)
_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def _fix_digits(tok: str) -> tuple[str, bool]:
    """OCR often reads 0 as O, 1 as l/I, 5 as S. Repair only tokens that are otherwise numeric."""
    fixed = tok.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1").replace("i", "1").replace("S", "5").replace("B", "8")
    return fixed, fixed != tok


def _num(tok: str) -> Optional[float]:
    t = tok.replace(",", ".") if re.fullmatch(r"\d+,\d{1,2}", tok) else tok.replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def _parse_date(text: str) -> Optional[dict]:
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})(?!\d)", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
        if not 1990 <= y <= date.today().year + 1:
            return None
        ambiguous = d <= 12 and mo <= 12 and d != mo
        try:
            return {"iso": date(y, mo, d).isoformat(), "raw": m.group(0), "ambiguous": ambiguous, "assumed_format": "DD/MM/YYYY"}
        except ValueError:
            try:
                return {"iso": date(y, d, mo).isoformat(), "raw": m.group(0), "ambiguous": True, "assumed_format": "MM/DD/YYYY"}
            except ValueError:
                return None
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if m:
        try:
            return {"iso": date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), "raw": m.group(0), "ambiguous": False, "assumed_format": "YYYY-MM-DD"}
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})\s*([A-Za-z]{3})[a-z]*[ ,.-]+(\d{4})\b", text)
    if m and m.group(2).lower() in _MONTHS:
        try:
            return {"iso": date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))).isoformat(), "raw": m.group(0), "ambiguous": False, "assumed_format": "D Mon YYYY"}
        except ValueError:
            return None
    return None


def _alias_re(alias: str, anchor: bool) -> re.Pattern:
    a = re.escape(alias.lower()).replace(r"\ ", r"\s*")
    pre = r"^\W*(?:\d{1,2}[.)]?\s*)?" if anchor else r"(?<![\w])"
    return re.compile(pre + a + r"(?![a-z])", re.I)


@lru_cache
def _compiled() -> dict:
    out = {}
    for key, spec in fields()["parameters"].items():
        al = sorted(spec["aliases"], key=len, reverse=True)
        out[key] = [(a, _alias_re(a, bool(spec.get("anchor_line_start")))) for a in al]
    return out


def _unit_in(text: str) -> tuple[Optional[str], Optional[str]]:
    """Returns (normalised unit, unsupported unit text). Longest unit string first so 'kg/ha' wins over 'g/kg'."""
    f = fields()
    low = text.lower()
    for u in sorted(f["unsupported_units"], key=len, reverse=True):
        if re.search(r"(?<![a-z])" + re.escape(u) + r"(?![a-z])", low):
            return None, u
    for raw, norm in sorted(f["units"].items(), key=lambda kv: len(kv[0]), reverse=True):
        pat = r"(?<![a-z])" + re.escape(raw) + (r"" if raw == "%" else r"(?![a-z])")
        if raw == "%":
            if "%" in low:
                return norm, None
            continue
        if re.search(pat, low):
            return norm, None
    return None, None


def _word_conf(words: list[dict], token: str) -> Optional[float]:
    for w in words:
        if token in w["t"] or w["t"] in token and len(w["t"]) > 1:
            return w["c"]
    return None


def parse(extraction: dict) -> dict:
    """Parses extracted lines into reviewable fields. Returns {'fields', 'not_equivalent', 'metadata', 'warnings', 'parser_version'}."""
    f = fields(); comp = _compiled()
    min_conf = float(settings.soil_ocr_min_confidence)
    all_lines = [ln for pg in extraction["pages"] for ln in pg["lines"]]
    found: dict[str, dict] = {}
    not_eq: list[dict] = []
    warnings: list[str] = []

    def add(key: str, rec: dict):
        # first occurrence wins; a second, different value is reported as a conflict instead of silently replacing the first
        if key in found:
            if rec.get("value") != found[key].get("value") or rec.get("text") != found[key].get("text"):
                found[key].setdefault("flags", []).append("duplicate_label_different_value")
                found[key]["needs_review"] = True
                found[key]["explanation"] += " The report lists this parameter more than once with different values."
            return
        found[key] = rec

    for idx, ln in enumerate(all_lines):
        text = ln["text"]; low = text.lower()
        words = ln.get("words") or []
        matched_key = None; matched_alias = None; m_obj = None; ambiguous = False
        for key, pats in comp.items():
            spec = f["parameters"][key]
            for ne in spec.get("not_equivalent", []):
                if re.search(r"(?<![a-z0-9])" + re.escape(ne) + r"(?![a-z0-9])", low):
                    not_eq.append({"label": text[:90], "would_be": spec["label"], "reason": f"'{ne}' is a different quantity from {spec['label'].lower()}, so it was not used."})
                    matched_key = "__ne__"; break
            if matched_key == "__ne__":
                break
            for alias, rx in pats:
                m = rx.search(text)
                if m:
                    matched_key, matched_alias, m_obj = key, alias, m; break
            if matched_key:
                break
        if matched_key in (None, "__ne__"):
            continue
        spec = f["parameters"][matched_key]
        if matched_key == "nitrogen" and not re.search(r"avail|kmno4|permanganate", low):
            ambiguous = True
        rest = text[m_obj.end():]
        # ---- text-valued parameters
        if spec.get("text_valued"):
            vocab = f["texture_words"] if matched_key == "texture" else f["drainage_words"]
            val = None
            for w in sorted(vocab, key=len, reverse=True):
                if re.search(r"(?<![a-z])" + re.escape(w).replace(r"\ ", r"\s+") + r"(?![a-z])", rest.lower()):
                    val = vocab[w]; break
            raw = rest.strip(" :-|\t")[:40]
            if raw or val:
                add(matched_key, {"parameter": matched_key, "value": None, "text": val, "unit": None, "original_value": None, "original_unit": None, "raw": text[:120], "confidence": None,
                                  "method": None, "reference_range": None, "rating": None, "needs_review": val is None, "flags": ([] if val else ["class_not_supported"]), "converted": False,
                                  "reported_text": raw,
                                  "explanation": ("Reported class read from the report." if val else f"The report says '{raw}', which is not one of the supported classes; choose the nearest class or leave unknown.")})
            continue
        # ---- numeric parameters
        method = None
        for m_ in spec.get("methods", []):
            if m_ in low:
                method = m_; break
        paren = re.findall(r"\(([^)]*)\)", rest)
        unit, bad_unit = _unit_in(" ".join(paren) + " " + rest)
        cleaned = re.sub(r"\([^)]*\)", " ", rest)
        cleaned = re.sub(r"\b\d+:\d+(?:\.\d+)?\b", " ", cleaned)
        nxt = ""
        cand = _NUM.search(cleaned)
        if cand is None and idx + 1 < len(all_lines) and not any(rx.search(all_lines[idx + 1]["text"]) for pats in comp.values() for _, rx in pats):
            nxt = all_lines[idx + 1]["text"]; cleaned = nxt; cand = _NUM.search(cleaned)       # value wrapped onto the next line
        if cand is None:
            continue
        tok = cand.group(2)
        fixed_tok, repaired = _fix_digits(tok)
        value = _num(fixed_tok)
        if value is None:
            continue
        after = cleaned[cand.end():]
        if unit is None and bad_unit is None:
            unit, bad_unit = _unit_in(after)
        rng = _RANGE.search(after)
        rating = _RATING.search(after)
        conf_raw = _word_conf(words, tok.replace(",", ".")) if words else None
        if conf_raw is None and words:
            conf_raw = _word_conf(words, tok)
        confidence = round(conf_raw / 100.0, 3) if conf_raw is not None else None
        flags: list[str] = []
        if repaired:
            flags.append("ocr_digit_repaired")
        if confidence is not None and conf_raw < min_conf:
            flags.append("low_ocr_confidence")
        if cand.group(1):
            flags.append("comparator_symbol")
        if ambiguous:
            flags.append("label_not_clearly_available")
        orig_unit = unit
        canon_unit_for_cr = None; conv = False; value_out = value; note = ""
        if bad_unit:
            flags.append("unsupported_unit")
            note = f"The report uses '{bad_unit}', which this system does not convert. Enter the value manually in a supported unit."
            value_out = None
        elif matched_key == "ph":
            orig_unit = "pH"; canon_unit_for_cr = "pH"
        elif unit is None:
            flags.append("unit_missing")
            note = "No unit was found next to the value, so none is assumed. Choose the unit shown on your report."
        else:
            if matched_key == "organic_carbon" and unit == "g/kg":
                value_out, canon_unit_for_cr, conv = value / 10.0, "%", True
                note = "Reported in g/kg; converted exactly to % (÷10)."
            elif unit in ("mg/kg", "ppm") and matched_key in ("nitrogen", "phosphorus", "potassium"):
                canon_unit_for_cr = unit; conv = True
                note = "Reported in mg/kg (ppm). Converted to kg/ha with the usual ×2.24 (15 cm layer, bulk density 1.12 g/cm³), which is approximate; check against your laboratory."
            elif unit == "mS/cm" or unit in ("µS/cm", "uS/cm"):
                canon_unit_for_cr = unit; conv = True
                note = "Converted to dS/m (1 mS/cm = 1 dS/m; 1000 µS/cm = 1 dS/m)."
            elif unit in spec["units"]:
                canon_unit_for_cr = unit
            else:
                flags.append("unit_not_expected")
                note = f"Unit '{unit}' is not normally used for {spec['label'].lower()}."
                value_out = None
        canon = None
        if value_out is not None and canon_unit_for_cr:
            try:
                canon = cr.canonical(matched_key, value_out, canon_unit_for_cr)
            except ValueError as e:
                flags.append("out_of_range")
                note = (note + " " if note else "") + str(e) + "."
        if matched_key in ("phosphorus",) and method and method != "olsen":
            flags.append("method_differs")
            note += f" Method '{method}' differs from Olsen; values from different extraction methods are not interchangeable."
        if matched_key == "organic_carbon" and "organic matter" in low:
            flags.append("reported_as_organic_matter")
        needs_review = bool(flags)
        rec = {"parameter": matched_key, "value": canon["value"] if canon else None, "text": None, "unit": canon["unit"] if canon else None,
               "original_value": value, "original_unit": orig_unit, "raw": text[:120], "confidence": confidence, "method": method,
               "reference_range": [float(rng.group(1)), float(rng.group(2))] if rng else None, "rating": rating.group(1).lower() if rating else None,
               "needs_review": needs_review, "flags": flags, "converted": conv,
               "explanation": ("Read from the report." + (" " + note.strip() if note else ""))}
        if canon is None and "unit_missing" in flags:
            rec["value"] = None
        add(matched_key, rec)

    # ---- metadata
    meta: dict = {"sample_id": None, "lab_name": None, "report_date": None, "sampling_date": None, "notes": []}
    for ln in all_lines[:60]:
        low = ln["text"].lower()
        for kind in ("report_date", "sampling_date"):
            if meta[kind]:
                continue
            for lab in f["metadata_labels"][kind]:
                if lab in low:
                    seg = ln["text"][low.index(lab) + len(lab):]
                    # stop at the next label on the same line (several labels often share one line)
                    seg = re.split(r"(?i)\b(report date|date of report|sample\s*(?:no|id|number)|date of sampling|sampling date)\b", seg)[0]
                    d = _parse_date(seg)
                    if d:
                        meta[kind] = d
                        if d["ambiguous"]:
                            meta["notes"].append(f"{kind.replace('_', ' ').title()} '{d['raw']}' could be day/month or month/day; day first was assumed. Please check.")
                    break
        if not meta["sample_id"]:
            for lab in f["metadata_labels"]["sample_id"]:
                m = re.search(r"(?i)" + re.escape(lab) + r"\.?\s*(?:no\.?|number|id|code)?\s*[:#.\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})", ln["text"])
                if m and re.search(r"\d", m.group(1)):
                    meta["sample_id"] = m.group(1); break
    for ln in all_lines[:10]:
        if any(k in ln["text"].lower() for k in f["lab_name_keywords"]) and 6 <= len(ln["text"]) <= 120:
            meta["lab_name"] = re.sub(r"\s+", " ", ln["text"]).strip(" -|:"); break

    if not found:
        warnings.append("No supported soil measurements were recognised in this report. Check that the report is readable and in English.")
    mean_conf = [p["mean_conf"] for p in extraction["pages"] if p.get("mean_conf") is not None]
    if mean_conf and float(np.mean(mean_conf)) < min_conf:
        warnings.append("The scan is hard to read (low OCR confidence). Every value must be checked against the original report.")
    return {"parser_version": PARSER_VERSION, "fields": found, "not_equivalent": not_eq, "metadata": meta, "warnings": warnings}


def scan(data: bytes) -> dict:
    """extract + parse, with metadata about how the text was obtained (no full text is returned or stored)."""
    ex = extract(data)
    parsed = parse(ex)
    parsed["extraction"] = {"kind": ex["kind"], "engine": ex["engine"], "page_count": ex["page_count"],
                            "pages": [{"index": p["index"], "source": p["source"], "mean_confidence": p["mean_conf"], "line_count": len(p["lines"])} for p in ex["pages"]]}
    return parsed
