"""Enrichment Consumer — completes events that lack a brand_id or organization_id.

Reads from brand.mentions.enriched (post-dedup) and publishes the completed event to the
same topic, where the routing consumer picks it up. Because it also receives its own
output, it must skip events that are already complete; otherwise it would republish them
forever.

Producers normally know the brand, so most events need nothing. The rest are looked up in
the `brands` table by name. If several brands share the name, the event goes to the DLQ
(`brand_ambiguous`): guessing could hand one customer's mentions to another. The result is
not cached, since a second brand with the same name can be added at any time.

Why sync DB access: this consumer runs in a Celery worker thread, not in
FastAPI's async loop. Using `psycopg2` directly is correct here.
"""

from __future__ import annotations

import contextlib
from typing import Any

import structlog
from confluent_kafka import Message

from apps.api.config import get_settings
from apps.workers.consumers.base import BaseConsumer
from apps.workers.kafka.client import send_to_dlq
from apps.workers.kafka.schemas import BrandMentionEvent, mention_hash
from apps.workers.kafka.topics import Topics
from ml.db import libpq_dsn

logger = structlog.get_logger(__name__)
settings = get_settings()


class EnrichmentConsumer(BaseConsumer):
    """Adds brand and organization IDs to the events that lack them."""

    group_id = "hallucin8-enrichment-consumer"
    input_topics = [Topics.BRAND_MENTIONS_ENRICHED]

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._db_conn = self._build_db_connection()

    def _build_db_connection(self) -> Any:
        try:
            import psycopg2

            return psycopg2.connect(libpq_dsn(settings.database_url_sync))
        except Exception as exc:
            logger.warning(
                "Cannot connect to DB for enrichment — brand lookup disabled", error=str(exc)
            )
            return None

    def process_message(self, event: BrandMentionEvent, raw_msg: Message) -> None:
        if event.brand_id and event.organization_id:
            self._skipped += 1
            return

        matches = self._find_brands(event)
        if len(matches) != 1:
            reason = "brand_ambiguous" if matches else "brand_not_found"
            send_to_dlq(
                self._producer,
                original_topic=raw_msg.topic() or "unknown",
                raw_bytes=raw_msg.value() or b"",
                reason=f"{reason}:{event.brand_name}",
            )
            self._failed += 1
            return

        brand_id, organization_id = matches[0]
        self._producer.produce(
            topic=Topics.BRAND_MENTIONS_ENRICHED,
            value=event.model_copy(
                update={
                    "brand_id": brand_id,
                    "organization_id": organization_id,
                    "content_hash": mention_hash(brand_id, event.raw_text),
                }
            ),
            key=brand_id,
        )
        self._processed += 1

    def _find_brands(self, event: BrandMentionEvent) -> list[tuple[str, str]]:
        """Return (brand_id, organization_id) of at most two brands matching the event."""
        if self._db_conn is None:
            return []
        try:
            with self._db_conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id::text, organization_id FROM brands
                    WHERE LOWER(name) = LOWER(%(name)s)
                      AND (%(org)s = '' OR organization_id = %(org)s)
                      AND (%(brand)s = '' OR id::text = %(brand)s)
                    LIMIT 2
                    """,
                    {
                        "name": event.brand_name.strip(),
                        "org": event.organization_id,
                        "brand": event.brand_id,
                    },
                )
                return list(cur.fetchall())
        except Exception as exc:
            logger.error("DB brand lookup failed", error=str(exc), brand_name=event.brand_name)
            with contextlib.suppress(Exception):
                self._db_conn.rollback()
            return []

    def __del__(self) -> None:
        if getattr(self, "_db_conn", None):
            with contextlib.suppress(Exception):
                self._db_conn.close()
