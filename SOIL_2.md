# Soil Intelligence 2.0 (what is built, what is not)

Open **Soil & crops > Soil Intelligence** (`/app/soil`). Farmer mode is the default; Expert mode adds "Advanced analytics" (the original measurement form, CSV upload and AI lab-report scanner, unchanged). Soil Color & Crop Recommendation (`/app/soil-color`) is unchanged.

Run `python backend/scripts/init_db.py` once to add the new `soil_observations` table.

Built and tested: overview with separate statuses (Not measured is never zero or healthy); photo scanner (quality check, CIELAB colour, visible cracks / stones / pale patches, wet-look cue); quick field questions; five illustrated-by-text field-test guides; observation history with thumbnails; cautious two-photo comparison; Observed / Possible / Measured separation; English + Kannada text and Listen (browser voice).

Not built: trained AI model (rules only, unvalidated), crust / erosion / roots / standing-water detection, Soil Health Card import, doorstep-test locator, validated crop engine (still the starter rule set), soil assistant questions, deterioration alerts, PyTorch training pipeline. Kannada needs native review.
