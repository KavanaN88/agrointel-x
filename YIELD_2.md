# Harvest & Yield Intelligence (/app/yield)

Run `python backend/scripts/init_db.py` once: it adds two nullable columns (`entered_quantity`, `entered_unit`) to `yield_records`. Existing rows are untouched and still display (in kg).

API (all in routers/platform.py, same /yield-records resource): POST accepts `quantity` + `unit` (kg|quintal|tonne) with the area taken from the farm, or the old `production_kg` shape. New: PUT /yield-records/{id}, GET /analytics/yield-summary, `season` filter. Production is stored in kg; the entered unit is kept for display. Exact duplicate submissions return 409.

Not built: any AI/ML yield prediction (none is validated; `services/yield_model.py` is only the interface and reports not_configured). Season is stored as text such as "Kharif 2025"; the season suggestion is a simple rule from the farm's planting month. Kannada text needs native review.
