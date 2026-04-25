import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import Database


def create_user(db: Database, tg_id: int, name: str):
    return db.ensure_user(tg_id, username=name.lower(), first_name=name)


def test_trip_search_and_booking_accept_flow(tmp_path):
    db = Database(str(tmp_path / "test.db"))

    driver_id = create_user(db, 1001, "Driver")
    passenger_id = create_user(db, 2001, "Passenger")

    trip_id = db.create_trip(
        driver_id,
        {
            "from_city": "Москва",
            "to_city": "Тверь",
            "departure_at": "2026-05-01 10:00",
            "price_per_seat": 1200,
            "seats_total": 3,
            "comment": "Без багажа",
        },
    )

    by_city = db.search_trips("Москва")
    assert len(by_city) == 1
    assert by_city[0]["id"] == trip_id

    by_route = db.search_trips("Москва", "Тверь")
    assert len(by_route) == 1

    booking_id = db.create_booking(trip_id, passenger_id, seats=1)
    assert booking_id is not None

    accepted = db.respond_booking(booking_id, "accept")
    assert accepted is True

    trip = db.get_trip(trip_id)
    assert trip["seats_available"] == 2


def test_booking_reject_and_duplicate_protection(tmp_path):
    db = Database(str(tmp_path / "test.db"))

    driver_id = create_user(db, 1002, "Driver2")
    passenger_id = create_user(db, 2002, "Passenger2")

    trip_id = db.create_trip(
        driver_id,
        {
            "from_city": "Казань",
            "to_city": "Самара",
            "departure_at": "2026-05-02 09:00",
            "price_per_seat": 900,
            "seats_total": 1,
            "comment": None,
        },
    )

    first = db.create_booking(trip_id, passenger_id, seats=1)
    assert first is not None

    # duplicate active booking should be blocked
    duplicate = db.create_booking(trip_id, passenger_id, seats=1)
    assert duplicate is None

    rejected = db.respond_booking(first, "reject", reason="Не подходит время")
    assert rejected is True

    # after rejection, user can create a new request
    second = db.create_booking(trip_id, passenger_id, seats=1)
    assert second is not None


def test_subscriptions_and_rating_uniqueness(tmp_path):
    db = Database(str(tmp_path / "test.db"))

    driver_id = create_user(db, 1003, "Driver3")
    passenger_id = create_user(db, 2003, "Passenger3")

    db.add_subscription(passenger_id, "Екатеринбург", "Пермь")
    subs = db.get_subscriptions(passenger_id)
    assert len(subs) == 1

    trip_id = db.create_trip(
        driver_id,
        {
            "from_city": "Екатеринбург",
            "to_city": "Пермь",
            "departure_at": "2026-05-03 12:00",
            "price_per_seat": 1500,
            "seats_total": 2,
            "comment": "Есть кондиционер",
        },
    )

    matched = list(db.subscribers_for_trip("Екатеринбург", "Пермь"))
    assert len(matched) == 1

    ok = db.add_rating(trip_id, passenger_id, driver_id, 5, "Отлично")
    assert ok is True

    duplicate = db.add_rating(trip_id, passenger_id, driver_id, 4, "Повтор")
    assert duplicate is False

    rating = db.user_rating(driver_id)
    assert round(rating["avg_rating"], 2) == 5.0
    assert rating["cnt"] == 1


def test_search_pagination(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    driver_id = create_user(db, 1004, "Driver4")

    for i in range(5):
        db.create_trip(
            driver_id,
            {
                "from_city": "Уфа",
                "to_city": f"Город{i}",
                "departure_at": f"2026-06-0{i+1} 10:00",
                "price_per_seat": 1000 + i,
                "seats_total": 2,
                "comment": None,
            },
        )

    page1 = db.search_trips("Уфа", limit=2, offset=0)
    page2 = db.search_trips("Уфа", limit=2, offset=2)

    assert len(page1) == 2
    assert len(page2) == 2
    assert page1[0]["id"] != page2[0]["id"]
