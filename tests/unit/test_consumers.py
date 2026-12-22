"""Unit tests: consumers with mocked Kafka and Redis clients."""

import json
from unittest.mock import MagicMock, patch

import pytest

from apps.workers.kafka.schemas import BrandMentionEvent, SourceType
from apps.workers.kafka.topics import Topics


def _make_event(**kwargs) -> BrandMentionEvent:
    defaults = {
        "brand_name": "AcmeCorp",
        "raw_text": "AcmeCorp test mention",
        "source_type": SourceType.MANUAL,
    }
    defaults.update(kwargs)
    return BrandMentionEvent(**defaults)


def _make_raw_msg(event: BrandMentionEvent) -> MagicMock:
    msg = MagicMock()
    msg.value.return_value = json.dumps(event.model_dump()).encode()
    msg.topic.return_value = Topics.BRAND_MENTIONS_RAW
    msg.error.return_value = None
    msg.offset.return_value = 0
    msg.partition.return_value = 0
    return msg


class FakeProducerClient:
    def __init__(self):
        self.produced: list[dict] = []

    def produce(self, topic, value, key=None):
        self.produced.append({"topic": topic, "value": value, "key": key})

    def flush(self, timeout=10.0):
        pass


# ---------------------------------------------------------------------------
# DeduplicationConsumer
# ---------------------------------------------------------------------------
class TestDeduplicationConsumer:
    def _make_consumer(self, redis_mock=None):
        from apps.workers.consumers.deduplication import DeduplicationConsumer

        mock_kafka_consumer = MagicMock()
        producer = FakeProducerClient()
        redis = redis_mock or MagicMock()
        return (
            DeduplicationConsumer(
                consumer=mock_kafka_consumer,
                producer_client=producer,
                redis_client=redis,
            ),
            producer,
            redis,
        )

    def test_new_message_forwarded_to_enriched_topic(self):
        consumer, producer, redis = self._make_consumer()
        redis.set.return_value = True  # NX succeeded → new message
        event = _make_event()
        consumer.process_message(event, _make_raw_msg(event))
        assert len(producer.produced) == 1
        assert producer.produced[0]["topic"] == Topics.BRAND_MENTIONS_ENRICHED

    def test_duplicate_message_dropped(self):
        consumer, producer, redis = self._make_consumer()
        redis.set.return_value = None  # NX failed → duplicate
        event = _make_event()
        consumer.process_message(event, _make_raw_msg(event))
        assert len(producer.produced) == 0
        assert consumer._skipped == 1

    def test_redis_failure_passes_message_through(self):
        consumer, producer, redis = self._make_consumer()
        redis.set.side_effect = Exception("Redis connection refused")
        event = _make_event()
        consumer.process_message(event, _make_raw_msg(event))
        # Fail-open: message forwarded despite Redis error
        assert len(producer.produced) == 1

    def test_dedup_key_uses_content_hash(self):
        consumer, producer, redis = self._make_consumer()
        redis.set.return_value = True
        event = _make_event(raw_text="unique content xyz")
        consumer.process_message(event, _make_raw_msg(event))
        # Verify the key contains the content hash
        call_args = redis.set.call_args
        key = call_args[0][0]
        assert event.content_hash in key


# ---------------------------------------------------------------------------
# RoutingConsumer
# ---------------------------------------------------------------------------
class TestRoutingConsumer:
    def _make_consumer(self):
        from apps.workers.consumers.routing import RoutingConsumer

        mock_kafka_consumer = MagicMock()
        producer = FakeProducerClient()
        # Never connect: a Redis on localhost would remember events between test runs and
        # drop them as duplicates, and it may belong to another project.
        with (
            patch.object(RoutingConsumer, "_build_db_connection", return_value=None),
            patch.object(RoutingConsumer, "_build_redis_connection", return_value=None),
        ):
            consumer = RoutingConsumer(consumer=mock_kafka_consumer, producer_client=producer)
        return consumer, producer

    def test_enriched_event_routed_to_embeddings(self):
        consumer, producer = self._make_consumer()
        event = _make_event(brand_id="uuid-123", organization_id="org-1")
        consumer.process_message(event, _make_raw_msg(event))
        topics = [p["topic"] for p in producer.produced]
        assert Topics.EMBEDDINGS_PENDING in topics

    def test_unenriched_event_skipped(self):
        consumer, producer = self._make_consumer()
        event = _make_event(brand_id="")  # not yet enriched
        consumer.process_message(event, _make_raw_msg(event))
        assert len(producer.produced) == 0
        assert consumer._skipped == 1

    def test_hallucination_keyword_triggers_alert(self):
        consumer, producer = self._make_consumer()
        event = _make_event(
            brand_id="uuid-123",
            organization_id="org-1",
            raw_text="This is totally incorrect about AcmeCorp",
        )
        consumer.process_message(event, _make_raw_msg(event))
        topics = [p["topic"] for p in producer.produced]
        assert Topics.HALLUCINATION_ALERTS in topics

    def test_normal_content_no_alert(self):
        consumer, producer = self._make_consumer()
        event = _make_event(
            brand_id="uuid-123",
            organization_id="org-1",
            raw_text="AcmeCorp is a great company with excellent support",
        )
        consumer.process_message(event, _make_raw_msg(event))
        topics = [p["topic"] for p in producer.produced]
        assert Topics.HALLUCINATION_ALERTS not in topics
        assert Topics.EMBEDDINGS_PENDING in topics


# ---------------------------------------------------------------------------
# EnrichmentConsumer
# ---------------------------------------------------------------------------
class TestEnrichmentConsumer:
    def _make_consumer(self, rows):
        from apps.workers.consumers.enrichment import EnrichmentConsumer

        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchall.return_value = rows
        producer = FakeProducerClient()
        with patch.object(EnrichmentConsumer, "_build_db_connection", return_value=db):
            consumer = EnrichmentConsumer(consumer=MagicMock(), producer_client=producer)
        return consumer, producer, db

    def test_does_not_republish_its_own_output(self):
        consumer, producer, _ = self._make_consumer([("brand-1", "org-1")])
        event = _make_event()
        consumer.process_message(event, _make_raw_msg(event))
        enriched = producer.produced[0]["value"]
        assert (enriched.brand_id, enriched.organization_id) == ("brand-1", "org-1")

        # It reads the topic it writes to, so it receives this event again.
        consumer.process_message(enriched, _make_raw_msg(enriched))
        assert len(producer.produced) == 1
        assert consumer._skipped == 1

    def test_ambiguous_name_is_not_assigned_to_anyone(self):
        consumer, producer, _ = self._make_consumer([("brand-1", "org-1"), ("brand-2", "org-2")])
        event = _make_event()
        consumer.process_message(event, _make_raw_msg(event))
        assert [p["topic"] for p in producer.produced] == [Topics.MENTIONS_DLQ]
        assert "brand_ambiguous" in str(producer.produced[0]["value"])

    def test_unknown_brand_goes_to_dlq(self):
        consumer, producer, _ = self._make_consumer([])
        event = _make_event()
        consumer.process_message(event, _make_raw_msg(event))
        assert [p["topic"] for p in producer.produced] == [Topics.MENTIONS_DLQ]
        assert "brand_not_found" in str(producer.produced[0]["value"])

    def test_lookup_is_limited_to_the_event_organization(self):
        consumer, _, db = self._make_consumer([("brand-1", "org-1")])
        event = _make_event(organization_id="org-1")
        consumer.process_message(event, _make_raw_msg(event))
        params = db.cursor.return_value.__enter__.return_value.execute.call_args[0][1]
        assert params["org"] == "org-1"


class TestMentionsStaySeparatePerBrand:
    def test_same_article_has_one_hash_per_brand(self):
        first = _make_event(brand_id="brand-1", organization_id="org-1")
        second = _make_event(brand_id="brand-2", organization_id="org-2")
        assert first.raw_text == second.raw_text
        assert first.content_hash != second.content_hash
        assert first.content_hash == _make_event(brand_id="brand-1").content_hash

    def test_same_name_in_two_organizations_has_two_hashes(self):
        assert (
            _make_event(organization_id="org-1").content_hash
            != _make_event(organization_id="org-2").content_hash
        )

    def test_vectors_are_keyed_by_mention_and_embedded_once(self):
        from ml.embeddings.service import EmbeddingService, _sha256

        service = EmbeddingService.__new__(EmbeddingService)
        mentions = [{"content_hash": h, "raw_text": "same"} for h in ("a", "b")]
        with patch.object(service, "embed_batch", return_value={_sha256("same"): [1.0]}):
            assert service.embed_mentions(mentions) == {"a": [1.0], "b": [1.0]}

    def test_producers_pass_on_brand_and_organization(self):
        from apps.workers.kafka.schemas import ReviewEvent, ReviewPlatform
        from apps.workers.producers.rss import RssProducer, RssProducerConfig

        config = RssProducerConfig(brand_name="AcmeCorp", brand_id="b", organization_id="o")
        event = RssProducer(config, producer_client=FakeProducerClient()).make_event(raw_text="x")
        review = ReviewEvent(
            brand_id="b", organization_id="o", platform=ReviewPlatform.G2, review_id="1", body="x"
        ).to_brand_mention("AcmeCorp")
        for mention in (event, review):
            assert (mention.brand_id, mention.organization_id) == ("b", "o")


# ---------------------------------------------------------------------------
# Topics constants
# ---------------------------------------------------------------------------
class TestTopics:
    def test_topic_names_stable(self):
        assert Topics.BRAND_MENTIONS_RAW == "brand.mentions.raw"
        assert Topics.BRAND_MENTIONS_ENRICHED == "brand.mentions.enriched"
        assert Topics.EMBEDDINGS_PENDING == "embeddings.pending"
        assert Topics.HALLUCINATION_ALERTS == "hallucination.alerts"
        assert Topics.MENTIONS_DLQ == "mentions.dlq"

    def test_topics_frozen(self):
        from dataclasses import FrozenInstanceError

        with pytest.raises((FrozenInstanceError, TypeError)):
            Topics.BRAND_MENTIONS_RAW = "hacked"  # type: ignore[misc]
