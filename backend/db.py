import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

import mysql.connector
from mysql.connector import MySQLConnection

from .config import get_settings

logger = logging.getLogger(__name__)


def _connection(database: str | None = None) -> MySQLConnection:
    settings = get_settings()
    kwargs = {
        "host": settings.mysql_host,
        "port": settings.mysql_port,
        "user": settings.mysql_user,
        "password": settings.mysql_password,
        "autocommit": False,
    }
    if database:
        kwargs["database"] = database
    return mysql.connector.connect(**kwargs)


@contextmanager
def get_connection() -> Iterator[MySQLConnection]:
    settings = get_settings()
    conn = _connection(settings.mysql_database)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    settings = get_settings()
    logger.info("Ensuring MySQL database and transcripts table exist")

    conn = _connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{settings.mysql_database}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        conn.commit()
    finally:
        cursor.close()
        conn.close()

    with get_connection() as db:
        cursor = db.cursor()
        try:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS transcripts (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    meeting_id VARCHAR(255) NOT NULL,
                    timestamp DATETIME NOT NULL,
                    text TEXT NOT NULL,
                    INDEX idx_transcripts_meeting_id (meeting_id),
                    INDEX idx_transcripts_timestamp (timestamp)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
        finally:
            cursor.close()


def insert_transcript(meeting_id: str, text: str, timestamp: datetime | None = None) -> int:
    created_at = timestamp or datetime.utcnow()

    with get_connection() as db:
        cursor = db.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO transcripts (meeting_id, timestamp, text)
                VALUES (%s, %s, %s)
                """,
                (meeting_id, created_at, text),
            )
            transcript_id = int(cursor.lastrowid)
            logger.info("Stored transcript row %s for meeting %s", transcript_id, meeting_id)
            return transcript_id
        finally:
            cursor.close()
