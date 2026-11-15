import random
from datetime import timedelta

import pytest

from auction_gen.generation.anomalies import AnomalyKind, AnomalyPolicy
from auction_gen.generation.catalog import Catalog
from auction_gen.generation.lots import LotGenerator
from auction_gen.generation.seasonality import daily_factor, weekly_factor
from auction_gen.models import SaleStatus


def generator(seed=42, probability=0.02):
    rng = random.Random(seed)
    return LotGenerator(Catalog(), AnomalyPolicy(probability, rng), rng, 100)


def test_seed_and_minute_are_reproducible_across_restart_and_call_order(at):
    first = generator().generate_batch(at)
    restarted = generator()
    restarted.generate_batch(at + timedelta(days=5))
    assert first == restarted.generate_batch(at)
    assert first == restarted.generate_batch(at)
    assert first != generator(seed=1).generate_batch(at)


def test_ids_and_local_session_numbers_are_unique(at):
    gen = generator()
    lots = [
        lot for minute in range(180) for lot in gen.generate_batch(at + timedelta(minutes=minute))
    ]
    assert len({lot.lot_sale_id for lot in lots}) == len(lots)
    assert len({(lot.auction_id, lot.lot_number) for lot in lots}) == len(lots)


def test_status_prices_and_foreign_keys(at):
    gen = generator(probability=0)
    lots = [
        lot for minute in range(100) for lot in gen.generate_batch(at + timedelta(minutes=minute))
    ]
    for lot in lots:
        assert 1 <= lot.auction_id <= 11 and 1 <= lot.model_id <= 40 and 1 <= lot.grade_id <= 11
        assert lot.event_ts == lot.event_ts.astimezone(at.tzinfo)
        assert lot.manufacture_year <= at.year
        assert lot.mileage_km >= 0 and lot.start_price_usd > 0
        if lot.sale_status == SaleStatus.SOLD:
            assert lot.final_price_usd >= lot.start_price_usd and lot.bids_count >= 5
        else:
            assert lot.final_price_usd == 0 and lot.bids_count < 5
        assert not lot.is_anomaly
    assert {lot.sale_status for lot in lots} == {SaleStatus.SOLD, SaleStatus.UNSOLD}


def test_all_anomalies_and_probability_boundaries(at):
    assert all(lot.is_anomaly for lot in generator(probability=1).generate_batch(at))
    for kind in AnomalyKind:
        gen = generator()
        gen._anomaly_policy.decide = lambda value=kind: value
        lot = gen.generate_batch(at)[0]
        assert lot.is_anomaly
        if kind == AnomalyKind.ACCIDENT_FULL_PRICE:
            assert gen._catalog.grades[lot.grade_id - 1].is_accident
        if kind in (AnomalyKind.PRICE_SPIKE, AnomalyKind.BID_WAR):
            assert lot.sale_status == SaleStatus.SOLD
            assert lot.final_price_usd > lot.start_price_usd


def test_seasonality(at):
    noon = at.replace(hour=13)
    assert daily_factor(noon) > daily_factor(noon.replace(hour=1))
    assert weekly_factor(noon, noon.weekday()) == 1
    assert weekly_factor(noon + timedelta(days=1), noon.weekday()) < 1


def test_batch_rejects_ambiguous_timestamps(at):
    with pytest.raises(ValueError):
        generator().generate_batch(at.replace(tzinfo=None))
    with pytest.raises(ValueError):
        generator().generate_batch(at.replace(second=1))
