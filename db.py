import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable


class Database:
    def __init__(self, path: str = "bot.db"):
        self.path = path
        self._init_schema()

    @contextmanager
    def conn(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self):
        with self.conn() as conn:
            conn.executescript(
                """
                PRAGMA foreign_keys = ON;
                PRAGMA journal_mode = WAL;
                PRAGMA synchronous = NORMAL;
                PRAGMA busy_timeout = 5000;

                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER UNIQUE NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    age INTEGER,
                    bio TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS trips (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    driver_id INTEGER NOT NULL,
                    from_city TEXT NOT NULL,
                    to_city TEXT NOT NULL,
                    departure_at TEXT NOT NULL,
                    price_per_seat REAL NOT NULL,
                    seats_total INTEGER NOT NULL,
                    seats_available INTEGER NOT NULL,
                    comment TEXT,
                    status TEXT NOT NULL DEFAULT 'published',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(driver_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS bookings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trip_id INTEGER NOT NULL,
                    passenger_id INTEGER NOT NULL,
                    requested_seats INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'requested',
                    rejection_reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(trip_id) REFERENCES trips(id),
                    FOREIGN KEY(passenger_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS route_subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    from_city TEXT NOT NULL,
                    to_city TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS ratings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trip_id INTEGER NOT NULL,
                    from_user_id INTEGER NOT NULL,
                    to_user_id INTEGER NOT NULL,
                    score INTEGER NOT NULL,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(trip_id, from_user_id, to_user_id),
                    FOREIGN KEY(trip_id) REFERENCES trips(id),
                    FOREIGN KEY(from_user_id) REFERENCES users(id),
                    FOREIGN KEY(to_user_id) REFERENCES users(id)
                );

                CREATE INDEX IF NOT EXISTS idx_users_telegram_id ON users(telegram_id);
                CREATE INDEX IF NOT EXISTS idx_trips_route_time ON trips(from_city, to_city, departure_at);
                CREATE INDEX IF NOT EXISTS idx_trips_from_time ON trips(from_city, departure_at);
                CREATE INDEX IF NOT EXISTS idx_trips_driver_status ON trips(driver_id, status);
                CREATE INDEX IF NOT EXISTS idx_bookings_trip_status ON bookings(trip_id, status);
                CREATE INDEX IF NOT EXISTS idx_bookings_passenger_status ON bookings(passenger_id, status);
                CREATE INDEX IF NOT EXISTS idx_subscriptions_route_active ON route_subscriptions(from_city, to_city, is_active);
                CREATE INDEX IF NOT EXISTS idx_ratings_to_user ON ratings(to_user_id);

                """
            )

    @staticmethod
    def now() -> str:
        return datetime.utcnow().isoformat(timespec="seconds")

    def ensure_user(self, telegram_id: int, username: str | None, first_name: str | None) -> int:
        now = self.now()
        with self.conn() as conn:
            row = conn.execute("SELECT id FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
            if row:
                conn.execute(
                    "UPDATE users SET username=?, first_name=?, updated_at=? WHERE telegram_id=?",
                    (username, first_name, now, telegram_id),
                )
                return row["id"]
            cur = conn.execute(
                """
                INSERT INTO users (telegram_id, username, first_name, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (telegram_id, username, first_name, now, now),
            )
            return cur.lastrowid

    def get_user(self, telegram_id: int):
        with self.conn() as conn:
            return conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()

    def update_profile(self, telegram_id: int, age: int | None, bio: str | None):
        with self.conn() as conn:
            conn.execute("UPDATE users SET age=?, bio=?, updated_at=? WHERE telegram_id=?", (age, bio, self.now(), telegram_id))

    def create_trip(self, driver_id: int, data: dict[str, Any]) -> int:
        now = self.now()
        with self.conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO trips (driver_id, from_city, to_city, departure_at, price_per_seat, seats_total, seats_available, comment, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'published', ?, ?)
                """,
                (
                    driver_id,
                    data["from_city"],
                    data["to_city"],
                    data["departure_at"],
                    data["price_per_seat"],
                    data["seats_total"],
                    data["seats_total"],
                    data.get("comment"),
                    now,
                    now,
                ),
            )
            return cur.lastrowid

    def search_trips(self, from_city: str, to_city: str | None = None, limit: int = 20, offset: int = 0):
        with self.conn() as conn:
            if to_city:
                return conn.execute(
                    """
                    SELECT t.*, u.first_name AS driver_name, u.telegram_id AS driver_tg,
                           COALESCE(AVG(r.score), 0) AS driver_rating, COUNT(r.id) AS rating_count
                    FROM trips t
                    JOIN users u ON u.id=t.driver_id
                    LEFT JOIN ratings r ON r.to_user_id=u.id
                    WHERE lower(t.from_city)=lower(?) AND lower(t.to_city)=lower(?)
                      AND t.status='published' AND t.seats_available>0
                    GROUP BY t.id
                    ORDER BY t.departure_at ASC
                    LIMIT ? OFFSET ?
                    """,
                    (from_city, to_city, limit, offset),
                ).fetchall()
            return conn.execute(
                """
                SELECT t.*, u.first_name AS driver_name, u.telegram_id AS driver_tg,
                       COALESCE(AVG(r.score), 0) AS driver_rating, COUNT(r.id) AS rating_count
                FROM trips t
                JOIN users u ON u.id=t.driver_id
                LEFT JOIN ratings r ON r.to_user_id=u.id
                WHERE lower(t.from_city)=lower(?)
                  AND t.status='published' AND t.seats_available>0
                GROUP BY t.id
                ORDER BY t.departure_at ASC
                LIMIT ? OFFSET ?
                """,
                (from_city, limit, offset),
            ).fetchall()

    def get_trip(self, trip_id: int):
        with self.conn() as conn:
            return conn.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()

    def get_user_by_id(self, user_id: int):
        with self.conn() as conn:
            return conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()

    def create_booking(self, trip_id: int, passenger_id: int, seats: int = 1):
        now = self.now()
        with self.conn() as conn:
            exists = conn.execute(
                "SELECT id FROM bookings WHERE trip_id=? AND passenger_id=? AND status IN ('requested', 'accepted')",
                (trip_id, passenger_id),
            ).fetchone()
            if exists:
                return None
            cur = conn.execute(
                """
                INSERT INTO bookings (trip_id, passenger_id, requested_seats, status, created_at, updated_at)
                VALUES (?, ?, ?, 'requested', ?, ?)
                """,
                (trip_id, passenger_id, seats, now, now),
            )
            return cur.lastrowid

    def get_booking(self, booking_id: int):
        with self.conn() as conn:
            return conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()

    def respond_booking(self, booking_id: int, action: str, reason: str | None = None) -> bool:
        with self.conn() as conn:
            booking = conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
            if not booking or booking["status"] != "requested":
                return False
            trip = conn.execute("SELECT * FROM trips WHERE id=?", (booking["trip_id"],)).fetchone()
            if not trip:
                return False
            now = self.now()
            if action == "accept":
                if trip["seats_available"] < booking["requested_seats"]:
                    return False
                conn.execute(
                    "UPDATE bookings SET status='accepted', updated_at=? WHERE id=?",
                    (now, booking_id),
                )
                seats_left = trip["seats_available"] - booking["requested_seats"]
                status = "full" if seats_left == 0 else trip["status"]
                conn.execute(
                    "UPDATE trips SET seats_available=?, status=?, updated_at=? WHERE id=?",
                    (seats_left, status, now, trip["id"]),
                )
                return True
            conn.execute(
                "UPDATE bookings SET status='rejected', rejection_reason=?, updated_at=? WHERE id=?",
                (reason, now, booking_id),
            )
            return True

    def get_user_bookings(self, user_id: int):
        with self.conn() as conn:
            return conn.execute(
                """
                SELECT b.*, t.from_city, t.to_city, t.departure_at
                FROM bookings b
                JOIN trips t ON t.id=b.trip_id
                WHERE b.passenger_id=?
                ORDER BY b.created_at DESC
                """,
                (user_id,),
            ).fetchall()

    def get_user_trips(self, user_id: int):
        with self.conn() as conn:
            return conn.execute(
                "SELECT * FROM trips WHERE driver_id=? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()

    def get_trip_bookings(self, trip_id: int):
        with self.conn() as conn:
            return conn.execute(
                """
                SELECT b.*, u.first_name, u.telegram_id
                FROM bookings b
                JOIN users u ON u.id=b.passenger_id
                WHERE b.trip_id=?
                ORDER BY b.created_at DESC
                """,
                (trip_id,),
            ).fetchall()

    def add_subscription(self, user_id: int, from_city: str, to_city: str):
        with self.conn() as conn:
            conn.execute(
                """
                INSERT INTO route_subscriptions (user_id, from_city, to_city, is_active, created_at)
                VALUES (?, ?, ?, 1, ?)
                """,
                (user_id, from_city, to_city, self.now()),
            )

    def get_subscriptions(self, user_id: int):
        with self.conn() as conn:
            return conn.execute(
                "SELECT * FROM route_subscriptions WHERE user_id=? AND is_active=1 ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()

    def subscribers_for_trip(self, from_city: str, to_city: str) -> Iterable[sqlite3.Row]:
        with self.conn() as conn:
            return conn.execute(
                """
                SELECT rs.*, u.telegram_id
                FROM route_subscriptions rs
                JOIN users u ON u.id=rs.user_id
                WHERE rs.is_active=1 AND lower(rs.from_city)=lower(?) AND lower(rs.to_city)=lower(?)
                """,
                (from_city, to_city),
            ).fetchall()

    def complete_trip(self, trip_id: int) -> bool:
        with self.conn() as conn:
            cur = conn.execute("UPDATE trips SET status='completed', updated_at=? WHERE id=? AND status!='completed'", (self.now(), trip_id))
            return cur.rowcount > 0

    def add_rating(self, trip_id: int, from_user_id: int, to_user_id: int, score: int, comment: str | None = None) -> bool:
        try:
            with self.conn() as conn:
                conn.execute(
                    "INSERT INTO ratings (trip_id, from_user_id, to_user_id, score, comment, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (trip_id, from_user_id, to_user_id, score, comment, self.now()),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def user_rating(self, user_id: int):
        with self.conn() as conn:
            return conn.execute(
                "SELECT COALESCE(AVG(score),0) as avg_rating, COUNT(*) as cnt FROM ratings WHERE to_user_id=?",
                (user_id,),
            ).fetchone()
