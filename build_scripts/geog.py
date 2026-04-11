from __future__ import annotations

import shutil
import time

from build_scripts.common import divider, download, extract, format_duration, log, section
from build_scripts.config import Workspace


GEOG_URL = "https://www2.mmm.ucar.edu/wrf/src/wps_files/geog_high_res_mandatory.tar.gz"


def download_geog(workspace: Workspace, log_path) -> None:
    if workspace.geog.exists():
        section("🔄 Downloading geography data", log_path)
        log("ℹ️ Geography static data already exists", log_path)
        return

    started = time.monotonic()
    section("🔄 Downloading geography data", log_path)
    log("⏳ Downloading the geography tarball", log_path)
    archive = workspace.downloads / "geog_high_res_mandatory.tar.gz"
    extracted = workspace.root / "WPS_GEOG"
    archive.unlink(missing_ok=True)
    if extracted.exists():
        shutil.rmtree(extracted)
    download(GEOG_URL, archive, None)
    extract(archive, workspace.root, None)
    archive.unlink(missing_ok=True)
    extracted.rename(workspace.geog)
    log("✅ Geography static data download and extraction complete", log_path)
    divider(log_path)
    log(f"⏰ WRF geog data download took: {format_duration(time.monotonic() - started)}", log_path)
