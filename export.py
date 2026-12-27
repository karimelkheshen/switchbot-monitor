import asyncio
import dataclasses
from time import time
from pathlib import Path
from csv import DictWriter
from contextlib import closing
from datetime import datetime, UTC

import config as cfg
from db import db_iter_readings
from models import Reading
from logger import log
from models import LogLevel


def generate_readings_export_file(
    start_date: datetime | None,
    end_date: datetime | None,
) -> Path | None:
    with closing(db_iter_readings(start_date, end_date, limit=None)) as readings:
        first_reading = next(readings, None)

        if first_reading is None:
            return None

        fieldnames = [field.name for field in dataclasses.fields(Reading)]

        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")
        file_name = f"{cfg.EXPORT_FILE_BASE_NAME}_{timestamp}.csv"
        out_file = cfg.DATA_DIR / file_name

        with out_file.open("w", newline="", encoding="UTF-8") as fout:
            writer = DictWriter(fout, fieldnames)
            writer.writeheader()
            writer.writerow(dataclasses.asdict(first_reading))

            for reading in readings:
                writer.writerow(dataclasses.asdict(reading))

    return out_file


def clean_up_stale_export_files() -> None:
    cutoff = time() - cfg.EXPORT_FILE_MAX_AGE_SECS
    pattern = f"{cfg.EXPORT_FILE_BASE_NAME}_*.csv"

    for file in cfg.DATA_DIR.glob(pattern):
        try:
            if file.stat().st_mtime < cutoff:
                file.unlink(missing_ok=True)
                log(f"Removed stale export file: {file.name}.")
        except FileNotFoundError:
            pass
        except OSError as exc:
            log(f"Failed to remove export file: {exc}", LogLevel.ERROR)


async def export_cleanup_loop() -> None:
    while True:
        await asyncio.to_thread(clean_up_stale_export_files)
        await asyncio.sleep(cfg.EXPORT_CLEANUP_INTERVAL_SECS)
