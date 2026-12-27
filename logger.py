import sqlite3
from datetime import datetime, UTC

from db import db_insert_log
from models import LogLevel


def log(message: str, log_level: LogLevel = LogLevel.INFO) -> None:
    try:
        db_insert_log(message, log_level)
    except sqlite3.Error as e:
        print(f"Failed to write log to db : {e}")
        print(f"[{datetime.now(UTC).isoformat()}] {log_level.upper()} - {message}")
