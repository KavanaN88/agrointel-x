"""AI soil analysis: photo service, report OCR + parser, validation, API, persistence, authorization, crop recommendation."""
from __future__ import annotations

import glob
import io
import json
import time
from datetime import date

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.config import settings
from app.services import soil_analysis_service as svc, soil_color as sc, soil_image_service as img_svc, soil_report_ocr_service as ocr, soil_validation_service as val

POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}
_F = next(iter(glob.glob("/usr/share/fonts/**/DejaVuSans.ttf", recursive=True) + glob.glob("/usr/share/fonts/**/LiberationSans-Regular.ttf", recursive=True)), None)
needs_ocr = pytest.mark.skipif(not ocr.ocr_status()["available"], reason="Tesseract OCR is not installed")
RNG = np.random.default_rng(7)

REPORT = ["UNIVERSITY OF AGRICULTURAL SCIENCES - SOIL TESTING LABORATORY", "Sample No: SHC-2026-04417     Report Date: 12/09/2026     Date of Sampling: 02/09/2026",
          "Parameter                         Result     Unit       Rating", "Soil pH (1:2.5)                    6.8        -          Neutral", "Electrical Conductivity            0.42       dS/m       Normal",
          "Organic Carbon (Walkley-Black)    0.62       %          Medium", "Available Nitrogen (KMnO4)         245        kg/ha      Low", "Available Phosphorus (Olsen)       18.5       kg/ha      Medium",
          "Available Potassium                310        kg/ha      High", "Sand                              48         %", "Silt                              30         %", "Clay                              22         %"]


def report_png(rows=REPORT, noise=0, rotate=0.0) -> bytes:
    f = ImageFont.truetype(_F, 26)
    im = Image.new("RGB", (1300, 60 + 55 * len(rows)), "white"); d = ImageDraw.Draw(im)
    for i, r in enumerate(rows):
        d.text((40, 40 + i * 55), r, fill="black", font=f)
    if rotate:
        im = im.rotate(rotate, expand=True, fillcolor="white")
    if noise:
        a = np.asarray(im).astype(np.int16) + RNG.normal(0, noise, (im.height, im.width, 3)); im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


def report_pdf_text(rows=REPORT) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b, pagesize=A4); y = 800
    for r in rows:
        c.setFont("Courier", 9); c.drawString(30, y, r); y -= 18
    c.save(); return b.getvalue()


def report_pdf_scanned(rows=REPORT) -> bytes:
    im = Image.open(io.BytesIO(report_png(rows))).convert("RGB"); b = io.BytesIO(); im.save(b, "PDF", resolution=150); return b.getvalue()


def soil_jpg(rgb=(120, 85, 60), size=(640, 480), noise=14, bg=None) -> bytes:
    a = np.clip(np.array(rgb)[None, None, :] + RNG.normal(0, noise, (size[1], size[0], 3)), 0, 255).astype(np.uint8); im = Image.fromarray(a)
    if bg:
        big = Image.new("RGB", (900, 700), bg); big.paste(im, (200, 150)); im = big
    b = io.BytesIO(); im.save(b, "JPEG"); return b.getvalue()


def P(res, api):
    return next(p for p in res["parameters"] if p["parameter"] == api)


# ---------------------------------------------------------------------------------------------------- photo service
def test_photo_analysis_gives_colour_and_texture_but_no_chemistry():
    r = img_svc.analyse_photo(soil_jpg((150, 70, 45)))
    assert r["visual_category"]["key"] in ("red_soil", "reddish_brown_soil") and r["detected_color"]["hsv"] and r["detected_color"]["lab"] and r["color_features"]["clusters"]
    assert r["surface_texture"]["status"] in ("preliminary", "indeterminate") and "aggregate_count" in (r["surface_texture"].get("metrics") or {"aggregate_count": 0})
    built = svc.from_photo(r)
    assert all(p["value"] is None and p["text"] is None and p["status"] == "unknown" and p["source"] == "unknown" for p in built["parameters"])
    assert "cannot" in P(built, "soil_ph")["explanation"].lower() and "organic carbon" in P(built, "organic_carbon")["explanation"].lower()


def test_photo_soil_type_model_is_reported_unavailable():
    st = img_svc.ModelRegistry.status()
    assert st["available"] is False and "Unknown" in st["reason"] and st["model_version"] is None


def test_background_interference_and_unsuitable_images():
    bg = img_svc.analyse_photo(soil_jpg(bg=(40, 90, 200)))
    assert bg["segmentation"]["soil_fraction"] < 0.8 and "background_interference" in {w["code"] for w in bg["quality"]["warnings"]}
    green = img_svc.analyse_photo(soil_jpg((40, 190, 60)))
    assert green["quality"]["suitable_for_analysis"] is False and green["visual_category"]["key"] == "other_unclassified"
    dark = img_svc.analyse_photo(soil_jpg((6, 6, 6), noise=2))
    assert dark["quality"]["suitable_for_analysis"] is False or dark["quality"]["level"] != "good"


@pytest.mark.parametrize("data", [b"", b"nope", b"\xff\xd8\xff" + b"0" * 80, b"GIF89a" + b"0" * 200])
def test_photo_rejects_bad_files(data):
    with pytest.raises(sc.ImageRejected):
        img_svc.analyse_photo(data)


def test_visual_config_is_configurable():
    assert img_svc.config()["category_map"]["red"]["label"] == "Red soil" and "unvalidated" not in img_svc.config()["note"].lower() and "NOT been validated" in img_svc.config()["note"]


# ---------------------------------------------------------------------------------------------------- report parser (no OCR needed)
def lines(*texts, conf=None):
    return {"pages": [{"index": 1, "source": "ocr" if conf else "text_layer", "mean_conf": conf, "lines": [{"text": t, "words": [{"t": w, "c": conf or 99.0} for w in t.split()]} for t in texts]}], "engine": None, "page_count": 1, "kind": "image"}


def F(parsed, key):
    return parsed["fields"].get(key)


def test_parser_reads_values_units_methods_ratings_ranges_metadata():
    p = ocr.parse(lines("Sample No: LAB-77421  Report Date: 25/09/2026", "Soil pH (1:2.5) 6.8 6.5 - 7.5 Neutral", "Organic Carbon (Walkley-Black) 0.62 % Medium", "Available Phosphorus (Olsen) 18.5 kg/ha Medium"))
    assert F(p, "ph")["value"] == 6.8 and F(p, "ph")["reference_range"] == [6.5, 7.5] and F(p, "ph")["rating"] == "neutral"
    assert F(p, "organic_carbon")["method"] == "walkley-black" and F(p, "phosphorus")["method"] == "olsen"
    assert p["metadata"]["sample_id"] == "LAB-77421" and p["metadata"]["report_date"]["iso"] == "2026-09-25" and F(p, "ph")["confidence"] == 0.99


def test_parser_missing_values_stay_missing_not_zero():
    p = ocr.parse(lines("Soil pH 6.2", "Available Potassium"))
    assert "potassium" not in p["fields"] and "ec" not in p["fields"] and F(p, "ph")["value"] == 6.2
    built = svc.from_report(p)
    assert P(built, "salinity_ec")["value"] is None and P(built, "salinity_ec")["status"] == "unknown" and P(built, "available_potassium")["value"] is None


@pytest.mark.parametrize("line,key,val_,unit,orig", [
    ("Available Nitrogen 110 mg/kg", "nitrogen", 246.4, "kg/ha", "mg/kg"), ("Org. Carbon 6.2 g/kg", "organic_carbon", 0.62, "%", "g/kg"),
    ("Electrical Conductivity 0.4 mS/cm", "ec", 0.4, "dS/m", "mS/cm"), ("Conductivity 420 µS/cm", "ec", 0.42, "dS/m", "µS/cm"), ("EC 0.5 mmhos/cm", "ec", 0.5, "dS/m", "dS/m"),
    ("Avail. P 20 ppm", "phosphorus", 44.8, "kg/ha", "ppm")])
def test_parser_units_and_alias_variants(line, key, val_, unit, orig):
    f = F(ocr.parse(lines(line)), key)
    assert f is not None and f["value"] == pytest.approx(val_, rel=1e-3) and f["unit"] == unit and f["original_unit"] == orig


def test_parser_converted_values_are_flagged_and_originals_kept():
    f = F(ocr.parse(lines("Available Nitrogen 110 mg/kg")), "nitrogen")
    assert f["converted"] and f["original_value"] == 110 and "approximate" in f["explanation"]


def test_parser_never_maps_different_quantities():
    p = ocr.parse(lines("Total Nitrogen 0.08 %", "Available P2O5 45 kg/ha", "Available K2O 300 kg/ha", "Kjeldahl N 0.1 %"))
    assert not p["fields"] and len(p["not_equivalent"]) >= 3 and "different quantity" in p["not_equivalent"][0]["reason"]


def test_parser_unit_missing_unsupported_and_ambiguous_label_need_review():
    p = ocr.parse(lines("Available Phosphorus 18", "Available Nitrogen 3 kg/acre", "Nitrogen 250 kg/ha"))
    assert "unit_missing" in F(p, "phosphorus")["flags"] and F(p, "phosphorus")["value"] is None and F(p, "phosphorus")["needs_review"]
    assert "unsupported_unit" in F(p, "nitrogen")["flags"] or "label_not_clearly_available" in F(p, "nitrogen")["flags"]


def test_parser_repairs_ocr_digit_confusions_and_flags_them():
    f = F(ocr.parse(lines("Soil pH O.8x" if False else "Soil pH 6.S", "Electrical Conductivity O.42 dS/m")), "ec")
    assert f["value"] == 0.42 and "ocr_digit_repaired" in f["flags"] and f["needs_review"]


def test_parser_low_confidence_is_flagged_and_confidence_is_real():
    p = ocr.parse(lines("Soil pH 6.8", conf=35.0))
    f = F(p, "ph")
    assert f["confidence"] == 0.35 and "low_ocr_confidence" in f["flags"] and f["needs_review"] and any("hard to read" in w for w in p["warnings"])


def test_parser_implausible_value_is_flagged_not_hidden():
    f = F(ocr.parse(lines("Soil pH 68")), "ph")
    assert f["value"] is None and "out_of_range" in f["flags"] and f["original_value"] == 68


def test_parser_duplicate_conflicting_labels_flagged():
    f = F(ocr.parse(lines("Soil pH 6.8", "pH 7.9")), "ph")
    assert "duplicate_label_different_value" in f["flags"] and f["needs_review"]


def test_parser_dates_ambiguous_and_invalid():
    p = ocr.parse(lines("Report Date: 03/04/2026   Date of Sampling: 31/02/2026"))
    assert p["metadata"]["report_date"]["ambiguous"] and any("day first" in n for n in p["metadata"]["notes"]) and p["metadata"]["sampling_date"] is None


def test_parser_texture_text_and_unsupported_class():
    p = ocr.parse(lines("Soil Texture : Clay Loam", "Drainage class: Well drained"))
    assert F(p, "texture")["text"] == "clay_loam" and F(p, "drainage")["text"] == "well"
    assert F(ocr.parse(lines("Texture: Sandy Clay")), "texture")["needs_review"] or F(ocr.parse(lines("Texture: Sandy Clay")), "texture")["text"] in ("sand", "clay")


def test_texture_derived_from_fractions_and_labelled():
    built = svc.from_report(ocr.parse(lines("Sand 30 %", "Silt 30 %", "Clay 40 %")))
    t = P(built, "texture_class")
    assert t["text"] == "clay" and t["status"] == "derived" and "Derived" in t["explanation"]


def test_unreadable_report_returns_nothing_instead_of_inventing():
    p = ocr.parse(lines("xx qq", "### ~~~"))
    assert p["fields"] == {} and p["warnings"]


# ---------------------------------------------------------------------------------------------------- OCR end to end (real Tesseract)
@needs_ocr
def test_ocr_reads_a_report_image():
    p = ocr.scan(report_png())
    f = p["fields"]
    assert f["ph"]["value"] == 6.8 and f["ec"]["value"] == 0.42 and f["organic_carbon"]["value"] == 0.62 and f["nitrogen"]["value"] == 245 and f["phosphorus"]["value"] == 18.5
    assert f["potassium"]["value"] == 310 and (f["sand"]["value"], f["silt"]["value"], f["clay"]["value"]) == (48, 30, 22)
    assert f["phosphorus"]["method"] == "olsen" and f["ph"]["confidence"] and 0 < f["ph"]["confidence"] <= 1
    assert p["metadata"]["sample_id"] == "SHC-2026-04417" and "LABORATORY" in p["metadata"]["lab_name"] and p["extraction"]["pages"][0]["source"] == "ocr"


@needs_ocr
def test_ocr_handles_skewed_noisy_photo_of_report():
    p = ocr.scan(report_png(noise=14, rotate=2.5))
    assert p["fields"]["ph"]["value"] == 6.8 and p["fields"]["potassium"]["value"] == 310


def test_pdf_text_layer_needs_no_ocr(monkeypatch):
    monkeypatch.setattr(settings, "soil_ocr_engine", "none")
    p = ocr.scan(report_pdf_text())
    assert p["extraction"]["pages"][0]["source"] == "text_layer" and p["fields"]["ph"]["value"] == 6.8 and p["fields"]["ph"]["confidence"] is None
    assert p["fields"]["nitrogen"]["value"] == 245 and p["fields"]["clay"]["value"] == 22


@needs_ocr
def test_scanned_pdf_uses_ocr():
    p = ocr.scan(report_pdf_scanned())
    assert p["extraction"]["pages"][0]["source"] == "ocr" and p["fields"]["ph"]["value"] == 6.8


@needs_ocr
def test_noise_image_is_not_a_report():
    a = RNG.integers(0, 255, (600, 800, 3), dtype=np.uint8); b = io.BytesIO(); Image.fromarray(a).save(b, "PNG")
    p = ocr.scan(b.getvalue())
    assert p["fields"] == {}


def test_report_rejections(monkeypatch):
    for data in (b"", b"hello world", b"%PDF-1.4 broken", b"GIF89a....", b"\xff\xd8\xff\xe0 short"):
        with pytest.raises(ocr.ReportRejected):
            ocr.extract(data)
    monkeypatch.setattr(settings, "soil_report_max_mb", 0)
    with pytest.raises(ocr.ReportRejected):
        ocr.extract(report_pdf_text())


def test_pdf_page_limit_and_encryption(monkeypatch):
    from pypdf import PdfReader, PdfWriter
    r = PdfReader(io.BytesIO(report_pdf_text())); w = PdfWriter()
    for _ in range(3):
        w.add_page(r.pages[0])
    b = io.BytesIO(); w.write(b)
    monkeypatch.setattr(settings, "soil_report_max_pages", 2)
    with pytest.raises(ocr.ReportRejected, match="limit"):
        ocr.extract(b.getvalue())
    w2 = PdfWriter(); w2.add_page(r.pages[0]); w2.encrypt("pw"); e = io.BytesIO(); w2.write(e)
    with pytest.raises(ocr.ReportRejected, match="password"):
        ocr.extract(e.getvalue())


def test_ocr_unavailable_message_when_needed(monkeypatch):
    monkeypatch.setattr(settings, "soil_ocr_engine", "none")
    with pytest.raises(ocr.OcrUnavailable):
        ocr.extract(report_png())


# ---------------------------------------------------------------------------------------------------- validation
def M(api, v=None, src="laboratory_report", **kw):
    return {"parameter": api, "value": v, "source": src, **kw}


def test_validation_ranges_and_units():
    bad = val.validate([M("soil_ph", 14.2), M("salinity_ec", -1), M("organic_carbon", 150), M("available_nitrogen", 5, unit="stones")])
    assert not bad["ok"] and {i["parameter"] for i in bad["issues"] if i["severity"] == "error"} == {"soil_ph", "salinity_ec", "organic_carbon", "available_nitrogen"}
    ok = val.validate([M("soil_ph", 6.5), M("salinity_ec", 0.4, unit="dS/m"), M("available_phosphorus", 12, unit="kg/ha", method="olsen")])
    assert ok["ok"] and all(p["status"] == "valid" for p in ok["parameters"])


def test_validation_unit_conversion_and_warnings():
    r = val.validate([M("available_nitrogen", 100, unit="mg/kg"), M("available_phosphorus", 10, unit="kg/ha", method="bray")])
    n = next(p for p in r["normalised"] if p["parameter"] == "available_nitrogen")
    assert n["value"] == pytest.approx(224) and n["original_unit"] == "mg/kg" and {i["code"] for i in r["issues"]} >= {"approximate_conversion", "method_differs"}


def test_validation_fraction_totals():
    assert val.validate([M("sand_percentage", 48), M("silt_percentage", 30), M("clay_percentage", 22)])["texture_check"]["status"] == "ok"
    assert val.validate([M("sand_percentage", 48), M("silt_percentage", 30), M("clay_percentage", 23.5)])["texture_check"]["status"] == "ok"       # within ±2
    w = val.validate([M("sand_percentage", 48), M("silt_percentage", 30), M("clay_percentage", 25)])
    assert w["texture_check"]["status"] == "warning" and w["ok"]
    e = val.validate([M("sand_percentage", 60), M("silt_percentage", 30), M("clay_percentage", 30)])
    assert not e["ok"] and e["texture_check"]["status"] == "error"
    assert not val.validate([M("sand_percentage", 80), M("silt_percentage", 40)])["ok"]


def test_validation_texture_mismatch_and_conflicts_and_unknown():
    r = val.validate([M("sand_percentage", 30), M("silt_percentage", 30), M("clay_percentage", 40), M("texture_class", None, text="sandy_loam")])
    assert any(i["code"] == "texture_mismatch" for i in r["issues"]) and r["texture_check"]["derived_class"] == "clay"
    c = val.validate([M("soil_ph", 6.8), M("soil_ph", 7.6, src="manual_entry")])
    assert c["conflicts"] and len(c["conflicts"][0]["candidates"]) == 2
    u = val.validate([M("salinity_ec", None, src="unknown")])
    assert u["ok"] and "salinity_ec" in u["missing"] and u["normalised"] == [] and u["parameters"][0]["value"] is None


def test_photo_can_never_be_a_chemical_source():
    r = val.validate([M("soil_ph", 6.5, src="preliminary_image_analysis"), M("soil_moisture", 20, src="preliminary_image_analysis")])
    assert not r["ok"] and all(i["code"] == "photo_cannot_measure" for i in r["issues"])


def test_estimates_are_labelled():
    r = val.validate([M("soil_ph", 6.5, src="validated_ml_prediction")])
    assert r["ok"] and any(i["code"] == "estimate" for i in r["issues"])


# ---------------------------------------------------------------------------------------------------- API
@pytest.fixture(scope="module")
def c():
    from fastapi.testclient import TestClient
    from app.main import app
    settings.scheduler_enabled = False; settings.worker_enabled = False
    try:
        with TestClient(app) as cl:
            cl.get("/api/health").raise_for_status()
            yield cl
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


def _user(c):
    r = c.post("/api/auth/register", json={"full_name": "S S", "email": f"a{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    t = r.get("tokens", r); h = {"Authorization": "Bearer " + t["access_token"]}
    return h, c.get("/api/auth/me", headers=h).json()["id"]


def _farm(uid):
    from app.db import q_one
    return q_one("""INSERT INTO farms (user_id,name,boundary,area_ha,crop_type,planting_date,monitoring_status)
                    VALUES (%s,'F',ST_SetSRID(ST_GeomFromGeoJSON(%s),4326),2,'rice',%s,'active') RETURNING *""", (uid, json.dumps(POLY), date(2026, 6, 1)))


def post_img(c, h, data, name="s.jpg", ctype="image/jpeg", **form):
    return c.post("/api/soil/analyze-image", headers=h, files={"file": (name, data, ctype)}, data=form)


def post_rep(c, h, data, name="r.png", ctype="image/png", **form):
    return c.post("/api/soil/analyze-report", headers=h, files={"file": (name, data, ctype)}, data=form)


def test_endpoints_require_auth(c):
    for path in ("/api/soil/config", "/api/soil/analyses"):
        assert c.get(path).status_code in (401, 403)
    for path in ("/api/soil/analyze-image", "/api/soil/analyze-report", "/api/soil/validate-measurements", "/api/soil/apply-analysis", "/api/soil/recommend-crops"):
        assert c.post(path, json={}).status_code in (401, 403)


def test_config_endpoint_reports_limits_ocr_and_no_model(c):
    h, _ = _user(c)
    d = c.get("/api/soil/config", headers=h).json()
    assert d["limits"]["image_max_mb"] == settings.soil_image_max_mb and d["soil_type_model"]["available"] is False and "available" in d["ocr"] and len(d["parameters"]) == 12
    assert "tesseract" not in json.dumps(d).lower() or "path" not in json.dumps(d).lower()


def test_analyze_image_api_stores_analysis_without_keeping_the_file(c):
    from app.db import q_one
    h, uid = _user(c); f = _farm(uid)
    r = post_img(c, h, soil_jpg(), farm_id=str(f["id"]))
    assert r.status_code == 201, r.text
    d = r.json()
    assert len(d["parameters"]) == 12 and all(p["value"] is None for p in d["parameters"]) and d["visual"]["visual_category"]["label"]
    row = q_one("SELECT file_data IS NULL AS nofile, storage_backend, file_sha256, model_version FROM soil_analyses WHERE id=%s", (d["analysis_id"],))
    assert row["nofile"] and row["storage_backend"] is None and row["file_sha256"] and row["model_version"] is None


def test_keep_file_option_stores_stripped_copy_and_delete_removes_everything(c):
    from app.db import q_one
    h, uid = _user(c)
    d = post_img(c, h, soil_jpg(), keep_file="true").json()
    row = q_one("SELECT length(file_data) AS n, storage_backend FROM soil_analyses WHERE id=%s", (d["analysis_id"],))
    assert row["n"] > 100 and row["storage_backend"] == "database"
    assert c.delete(f"/api/soil/analyses/{d['analysis_id']}", headers=h).status_code == 204
    assert q_one("SELECT count(*) AS n FROM soil_analyses WHERE id=%s", (d["analysis_id"],))["n"] == 0


@pytest.mark.parametrize("data,name,ctype,code", [(b"hello", "a.jpg", "image/jpeg", 422), (soil_jpg(), "a.gif", "image/gif", 415), (soil_jpg(size=(40, 40)), "t.jpg", "image/jpeg", 422),
                                                  (b"\xff\xd8\xff" + b"0" * (settings.soil_image_max_mb * 1024 * 1024 + 10), "big.jpg", "image/jpeg", 422), (b"x" * 200, "a.pdf", "application/pdf", 415)])
def test_analyze_image_rejects_invalid(c, data, name, ctype, code):
    h, _ = _user(c)
    assert post_img(c, h, data, name, ctype).status_code == code


def test_extension_lies_are_caught_by_content(c):
    h, _ = _user(c)
    assert post_img(c, h, b"MZ\x90\x00 not an image at all" * 20, "evil.jpg", "image/jpeg").status_code == 422


@needs_ocr
def test_analyze_report_api_returns_reviewable_fields(c):
    h, uid = _user(c); f = _farm(uid)
    r = post_rep(c, h, report_png(), farm_id=str(f["id"]))
    assert r.status_code == 201, r.text
    d = r.json(); p = {x["parameter"]: x for x in d["parameters"]}
    assert p["soil_ph"]["value"] == 6.8 and p["soil_ph"]["source"] == "laboratory_report" and p["soil_ph"]["requires_confirmation"] and p["soil_ph"]["confidence"] > 0
    assert p["texture_class"]["status"] == "derived" and p["drainage"]["status"] == "unknown" and p["drainage"]["value"] is None
    assert d["metadata"]["sample_id"] == "SHC-2026-04417"


def test_analyze_report_pdf_text_layer_via_api(c, monkeypatch):
    monkeypatch.setattr(settings, "soil_ocr_engine", "none")
    h, _ = _user(c)
    r = post_rep(c, h, report_pdf_text(), "r.pdf", "application/pdf")
    assert r.status_code == 201, r.text
    assert {x["parameter"]: x for x in r.json()["parameters"]}["available_potassium"]["value"] == 310


def test_report_api_errors(c, monkeypatch):
    h, _ = _user(c)
    assert post_rep(c, h, b"%PDF-1.4 broken", "r.pdf", "application/pdf").status_code == 422
    assert post_rep(c, h, b"zzz", "r.txt", "text/plain").status_code == 415
    monkeypatch.setattr(settings, "soil_ocr_engine", "none")
    r = post_rep(c, h, report_png())
    assert r.status_code == 503 and "OCR" in r.json()["detail"]


def test_validate_endpoint(c):
    h, _ = _user(c)
    r = c.post("/api/soil/validate-measurements", headers=h, json={"measurements": [{"parameter": "soil_ph", "value": 15, "source": "manual_entry"}]})
    assert r.status_code == 200 and r.json()["ok"] is False
    assert c.post("/api/soil/validate-measurements", headers=h, json={"measurements": [{"parameter": "bogus", "value": 1}]}).status_code == 422


def _confirmed_payload(farm_id, analysis_id=None, **kw):
    ms = [{"parameter": "soil_ph", "value": 6.8, "source": "laboratory_report", "method": "1:2.5"}, {"parameter": "salinity_ec", "value": 0.42, "unit": "dS/m", "source": "laboratory_report"},
          {"parameter": "available_nitrogen", "value": 245, "unit": "kg/ha", "source": "laboratory_report"}, {"parameter": "sand_percentage", "value": 48, "source": "laboratory_report"},
          {"parameter": "silt_percentage", "value": 30, "source": "laboratory_report"}, {"parameter": "clay_percentage", "value": 22, "source": "laboratory_report"},
          {"parameter": "soil_moisture", "value": 18, "source": "calibrated_sensor", "calibration": {"device": "TDR-1", "calibrated_on": "2026-09-01"}},
          {"parameter": "drainage", "text": "moderate", "source": "manual_entry"}, {"parameter": "available_potassium", "value": None, "source": "unknown"},
          {"parameter": "organic_carbon", "value": 0.7, "source": "validated_ml_prediction"}]
    return {"farm_id": str(farm_id), "analysis_id": analysis_id, "confirm": True, "measurements": ms, "lab_name": "UAS Lab", "sample_identifier": "SHC-1", "tested_on": date.today().isoformat(), **kw}


def test_apply_requires_confirmation_and_valid_data(c):
    h, uid = _user(c); f = _farm(uid)
    p = _confirmed_payload(f["id"]); p["confirm"] = False
    assert c.post("/api/soil/apply-analysis", headers=h, json=p).status_code == 422
    bad = _confirmed_payload(f["id"]); bad["measurements"].append({"parameter": "soil_ph", "value": 6.8, "source": "laboratory_report"})
    assert c.post("/api/soil/apply-analysis", headers=h, json=_confirmed_payload(f["id"], measurements=[{"parameter": "clay_percentage", "value": 70, "source": "manual_entry"}, {"parameter": "sand_percentage", "value": 60, "source": "manual_entry"}, {"parameter": "silt_percentage", "value": 5, "source": "manual_entry"}])).status_code == 422
    conflict = _confirmed_payload(f["id"], measurements=[{"parameter": "soil_ph", "value": 6.8, "source": "laboratory_report"}, {"parameter": "soil_ph", "value": 7.9, "source": "manual_entry"}])
    r = c.post("/api/soil/apply-analysis", headers=h, json=conflict)
    assert r.status_code == 409 and r.json()["detail"]["validation"]["conflicts"]


def test_apply_saves_provenance_splits_sources_and_keeps_unknown_null(c):
    from app.db import q_all, q_one
    h, uid = _user(c); f = _farm(uid)
    a = post_img(c, h, soil_jpg((150, 70, 45)), farm_id=str(f["id"])).json()
    r = c.post("/api/soil/apply-analysis", headers=h, json=_confirmed_payload(f["id"], a["analysis_id"], color_category="reddish_brown"))
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["soil_sample_id"] and any(n["parameter"] == "organic_carbon" for n in d["not_saved_as_tests"])        # ML estimate is not stored as a soil test
    rows = {t["source_type"]: t for t in q_all("SELECT * FROM soil_tests WHERE farm_id=%s", (str(f["id"]),))}
    assert set(rows) == {"laboratory", "sensor", "field_observation"}
    lab = rows["laboratory"]
    assert lab["ph"] == 6.8 and lab["ec_ds_m"] == 0.42 and lab["nitrogen_kg_ha"] == 245 and lab["potassium_kg_ha"] is None and lab["organic_carbon_pct"] is None
    assert lab["lab_name"] == "UAS Lab" and lab["sample_identifier"] == "SHC-1" and lab["provenance"]["soil_ph"]["method"] == "1:2.5"
    assert rows["sensor"]["moisture_pct"] == 18 and rows["sensor"]["provenance"]["soil_moisture"]["calibration"]["device"] == "TDR-1"
    assert rows["field_observation"]["drainage_class"] == "moderate" and str(rows["laboratory"]["analysis_id"]) == a["analysis_id"]
    s = q_one("SELECT detected_color FROM soil_samples WHERE id=%s", (d["soil_sample_id"],))
    assert s["detected_color"]["category"] == "reddish_brown" and s["detected_color"]["farmer_corrected"] is True
    an = q_one("SELECT status, confirmed_at, soil_sample_id FROM soil_analyses WHERE id=%s", (a["analysis_id"],))
    assert an["status"] == "confirmed" and an["confirmed_at"] and str(an["soil_sample_id"]) == d["soil_sample_id"]
    vals = {v["parameter"]: v for v in q_all("SELECT * FROM soil_analysis_values WHERE analysis_id=%s", (a["analysis_id"],))}
    assert vals["soil_ph"]["confirmed"] and vals["soil_ph"]["farmer_corrected"] and vals["available_potassium"]["final_value"] is None and not vals["available_potassium"]["confirmed"]
    assert c.post("/api/soil/apply-analysis", headers=h, json=_confirmed_payload(f["id"], a["analysis_id"])).status_code == 409       # no double save


def test_apply_rejects_foreign_farm_and_foreign_analysis(c):
    h1, u1 = _user(c); h2, u2 = _user(c); f1 = _farm(u1); f2 = _farm(u2)
    a1 = post_img(c, h1, soil_jpg(), farm_id=str(f1["id"])).json()
    assert c.post("/api/soil/apply-analysis", headers=h2, json=_confirmed_payload(f1["id"])).status_code == 404
    assert c.post("/api/soil/apply-analysis", headers=h2, json=_confirmed_payload(f2["id"], a1["analysis_id"])).status_code == 404
    assert c.get(f"/api/soil/analyses/{a1['analysis_id']}", headers=h2).status_code == 404
    assert c.delete(f"/api/soil/analyses/{a1['analysis_id']}", headers=h2).status_code == 404
    assert c.get("/api/soil/analyses", headers=h2).json() == []
    assert post_img(c, h2, soil_jpg(), farm_id=str(f1["id"])).status_code == 404


def test_existing_manual_soil_test_workflow_still_works_and_feeds_prefill(c):
    h, uid = _user(c); f = _farm(uid)
    r = c.post(f"/api/farms/{f['id']}/soil-tests", headers=h, json={"tested_on": date.today().isoformat(), "source_type": "laboratory", "ph": 6.1, "organic_carbon_pct": 0.7})
    assert r.status_code in (200, 201), r.text
    c.post("/api/soil/apply-analysis", headers=h, json=_confirmed_payload(f["id"]))
    ctx = c.get(f"/api/soil-color/context?farm_id={f['id']}", headers=h).json()
    props = {p["property"]: p for p in ctx["prefill"]}
    assert props["ec"]["value"] == 0.42 and props["drainage"]["text"] == "moderate" and props["ph"]["source"] == "lab_tested"
    assert len(c.get(f"/api/farms/{f['id']}/soil-tests", headers=h).json()) >= 3


def test_recommend_crops_uses_reliable_inputs_and_explains_gaps(c):
    h, uid = _user(c); f = _farm(uid)
    body = {"farm_id": str(f["id"]), "season": "kharif", "irrigation": "borewell", "measurements": [
        {"parameter": "soil_ph", "value": 6.5, "source": "laboratory_report"}, {"parameter": "texture_class", "text": "loam", "source": "manual_entry"},
        {"parameter": "organic_carbon", "value": 0.8, "source": "validated_ml_prediction"}, {"parameter": "soil_moisture", "value": 22, "source": "preliminary_image_analysis"}]}
    r = c.post("/api/soil/recommend-crops", headers=h, json=body)
    assert r.status_code == 201, r.text
    d = r.json(); rec = d["recommendation"]
    assert rec["results"] and rec["missing"] and "Preliminary" in d["evidence_note"] and "organic_carbon" in d["evidence_note"] and "unreviewed" in d["evidence_note"]
    srcs = {m["property"]: m["source"] for m in d["measurements"]}
    assert srcs["ph"] == "lab_tested" and srcs["organic_carbon"] == "model_estimated" and "moisture" not in srcs          # a photo can't supply moisture
    assert c.post("/api/soil/recommend-crops", headers=h, json={"farm_id": str(f["id"]), "measurements": [{"parameter": "soil_ph", "value": 15, "source": "manual_entry"}]}).status_code == 422


def test_retention_purges_stale_unconfirmed_analyses(c, monkeypatch):
    from app.db import q_one, q_exec
    h, uid = _user(c)
    a = post_img(c, h, soil_jpg()).json(); b = post_img(c, h, soil_jpg()).json()
    q_exec("UPDATE soil_analyses SET created_at = now() - interval '30 days' WHERE id=%s", (a["analysis_id"],))
    assert svc.purge_stale() >= 1
    assert q_one("SELECT count(*) AS n FROM soil_analyses WHERE id=%s", (a["analysis_id"],))["n"] == 0 and q_one("SELECT count(*) AS n FROM soil_analyses WHERE id=%s", (b["analysis_id"],))["n"] == 1


def test_new_measurement_source_can_be_registered():
    svc.register_source("unit_test_sensor", lambda farm=None, **k: [{"parameter": "soil_moisture", "value": 21.0, "text": None, "unit": "%", "source": "calibrated_sensor", "confidence": None, "method": None, "origin": "test", "measured_at": None}])
    try:
        assert any(m["source"] == "calibrated_sensor" for m in svc.existing_values({"id": "x"}) if m["origin"] == "test")
    finally:
        svc.SOURCES.pop("unit_test_sensor")
