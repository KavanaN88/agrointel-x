# Disease and pest detection: what is and is not included

**No trained disease or pest model is included.** The Crop photo check measures only the share of green, yellow, brown and dark pixels
(`backend/app/services/crop_photo.py`). It never names a disease or pest, and it says so in the app.

To add a real classifier you need your own labelled data and validation:
1. Collect field photos of your crops with labels confirmed by an agronomist (public sets such as PlantVillage are lab-style images and
   transfer poorly to field photos).
2. Train a small image classifier (for example a MobileNet fine-tune) and hold out photos from *different farms* to test it.
3. Report precision/recall per class. Do not ship it unless it beats a simple baseline on field photos.
4. Replace `analyse()` output with the model's top classes **plus** a "not sure" option, and keep the wording "possible, confirm with an
   agriculture officer".
