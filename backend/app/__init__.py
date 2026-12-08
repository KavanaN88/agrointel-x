"""AGROINTEL-X (AgriAgent Cloud) API.

Windows note: installing PostGIS (Stack Builder) sets system-wide PROJ_LIB / PROJ_DATA variables that point
at PostgreSQL's own, older proj.db. rasterio ships a newer PROJ, and it fails ("proj.db contains
DATABASE.LAYOUT.VERSION.MINOR = 2 whereas a number >= 6 is expected") when it reads that old file.
Pointing PROJ and GDAL at the data folders bundled inside the rasterio package avoids the clash.
This must run before rasterio is imported.
"""
import importlib.util
import os
from pathlib import Path

_spec = importlib.util.find_spec("rasterio")
if _spec and _spec.origin:
    _pkg = Path(_spec.origin).parent
    for _folder, _names in (("proj_data", ("PROJ_DATA", "PROJ_LIB")), ("gdal_data", ("GDAL_DATA",))):
        if (_pkg / _folder).is_dir():
            for _n in _names:
                os.environ[_n] = str(_pkg / _folder)
