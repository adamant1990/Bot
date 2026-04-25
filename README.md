# Telegram Bot — Поиск попутчиков (MVP Architecture)

## 1) Продуктовая цель и принципы UX

**Цель MVP:** быстро и безопасно сводить водителей и пассажиров без сложных меню.

**Принципы интерфейса:**
- Один пользователь = универсальный аккаунт (может быть водителем и пассажиром в любой момент).
- Главный экран — только ключевые действия (Inline Keyboard).
- Все сценарии — пошаговые, с кнопками «Назад»/«Отмена» и минимальным ручным вводом.
- Никаких длинных ветвистых меню: максимум 1–2 шага до целевого действия.

---

## 2) Информационная архитектура бота

### Главное меню (Inline Keyboard)
1. 🚗 Создать поездку (Я водитель)
2. 🔍 Найти поездку (Я пассажир)
3. 📋 Мои бронирования / Мои поездки
4. ⭐ Профиль и рейтинг
5. 🔔 Подписки на маршруты

### Доменная модель ролей
- **User** — единственная сущность пользователя.
- Роль не хранится как фиксированная, а выводится из контекста действия:
  - создает поездку → ведет себя как водитель,
  - бронирует поездку → ведет себя как пассажир.

---

## 3) User Flow (текстовая диаграмма)

### 3.1 Onboarding
`/start`
→ приветствие
→ запрос согласия на правила
→ быстрый профиль (имя, возраст, краткое описание; можно пропустить)
→ `Главное меню`

### 3.2 Сценарий водителя: создание поездки
`Главное меню`
→ `🚗 Создать поездку`
→ шаг 1: **Откуда** (кнопки популярных + текст)
→ шаг 2: **Куда**
→ шаг 3: **Дата и время** (preset-кнопки: сегодня/завтра + ручной ввод)
→ шаг 4: **Цена за место**
→ шаг 5: **Количество мест**
→ шаг 6: **Комментарий/детали** (опционально)
→ экран подтверждения
→ `Опубликовать` / `Редактировать`
→ после публикации:
   - создается запись поездки,
   - триггерятся подписки по маршруту,
   - поездка появляется в поиске.

### 3.3 Сценарий пассажира: поиск и бронь
`Главное меню`
→ `🔍 Найти поездку`
→ режим поиска:
   - `По городу отправления`
   - `По маршруту (Откуда → Куда)`
→ ввод параметров
→ выдача карточек поездок (пагинация)
→ в карточке видно: маршрут, дата/время, цена, свободные места, рейтинг и стаж водителя
→ `Забронировать место`
→ подтверждение заявки
→ статус `Запрос отправлен`
→ водитель получает push с inline-кнопками `Принять` / `Отклонить`.

### 3.4 Обработка бронирования водителем
Уведомление водителю:
- пассажир (имя, рейтинг, число завершенных поездок),
- запрошено N мест,
- комментарий (если есть),
- кнопки `✅ Принять` / `❌ Отклонить`.

При `Принять`:
- статус заявки `accepted`,
- уменьшаются свободные места,
- пассажиру push: «Ваша бронь подтверждена».

При `Отклонить`:
- статус `rejected`,
- пассажиру push с причиной (опционально).

### 3.5 Мои поездки/бронирования
`📋 Мои бронирования / Мои поездки`
→ табы:
- **Как пассажир**: sent/accepted/rejected/completed/cancelled
- **Как водитель**: upcoming/active/completed + список заявок

### 3.6 Подписки
`🔔 Подписки на маршруты`
→ `Создать подписку`
→ `Откуда` → `Куда`
→ сохранить
→ при публикации новой релевантной поездки отправлять уведомление с кнопкой `Открыть поездку`.

### 3.7 Рейтинг и завершение поездки
После наступления времени поездки + grace period:
- поездка переводится в `completed` (автоматически или через подтверждение).
- обоим участникам отправляется запрос:
  - оценка 1–5,
  - текстовый отзыв (опционально).
- агрегируется средний рейтинг в профиле.

---

## 4) Логика inline-кнопок и callback_data

### Формат callback_data
Рекомендуемый компактный формат:

`<entity>:<action>:<id>:<meta>`

Примеры:
- `trip:create:step_from`
- `trip:view:1452`
- `booking:request:9981`
- `booking:accept:9981`
- `booking:reject:9981`
- `search:mode:city`
- `search:mode:route`
- `sub:create:from`

> Ограничение Telegram: callback_data до 64 байт, поэтому для сложного состояния хранить шаги в БД/Redis, а в callback передавать только ключ.

### Машина состояний (FSM)
Хранить `conversation_state`:
- `state` (например, `trip_create.awaiting_from`)
- `payload` (частично собранные поля)
- `expires_at`

Логика обработки:
1. Получили callback или message.
2. Проверили авторизацию и валидность состояния.
3. Выполнили transition FSM.
4. Обновили сообщение (editMessageText/editMessageReplyMarkup).
5. Сохранили state.

### Правила идемпотентности
- Каждое действие по заявке проверяет текущий статус.
- Повторное нажатие `Принять/Отклонить` не ломает логику:
  - если уже обработано, вернуть «Заявка уже обработана».
- Использовать optimistic locking (version) или транзакцию с проверкой статуса.

---

## 5) Архитектура backend (детально)

### Компоненты
1. **Telegram Webhook API**
   - Принимает update'ы от Telegram.
2. **Bot Application Layer**
   - Роутинг команд, callback'ов, сообщений.
   - FSM диалогов.
3. **Domain Services**
   - TripService
   - SearchService
   - BookingService
   - SubscriptionService
   - RatingService
   - NotificationService
4. **Persistence Layer**
   - PostgreSQL (основная транзакционная БД)
   - Redis (FSM-состояния, дедупликация update_id, кэш поиска)
5. **Background Workers**
   - Отправка асинхронных уведомлений
   - Обработка подписок
   - Автозавершение поездок и запуск рейтинга
6. **Observability**
   - Логи (структурированные)
   - Метрики (latency, conversion, errors)
   - Alerting на падение webhook/queue.

### Почему так для MVP
- Простая монолитная кодовая база с четкими bounded contexts.
- Очередь/воркеры закрывают real-time уведомления и фоновые задачи.
- Можно масштабировать горизонтально API и workers независимо.

---

## 6) Схема данных (SQL + комментарии по NoSQL)

Ниже — рекомендуемая SQL-модель (PostgreSQL).

### 6.1 users
- `id` (uuid, pk)
- `telegram_id` (bigint, unique, not null)
- `username` (text, nullable)
- `first_name` (text)
- `last_name` (text, nullable)
- `age` (smallint, nullable)
- `bio` (text, nullable)
- `created_at`, `updated_at`
- `is_blocked` (bool default false)

Индексы:
- unique(`telegram_id`)

### 6.2 user_stats (агрегаты)
- `user_id` (uuid, pk, fk -> users)
- `trips_as_driver_count` (int)
- `trips_as_passenger_count` (int)
- `completed_trips_count` (int)
- `rating_avg` (numeric(2,1))
- `rating_count` (int)
- `member_since` (timestamp)

### 6.3 trips
- `id` (uuid, pk)
- `driver_id` (uuid, fk -> users)
- `from_city` (text)
- `from_geo` (point/geography, nullable)
- `to_city` (text)
- `to_geo` (point/geography, nullable)
- `departure_at` (timestamp)
- `price_per_seat` (numeric(10,2))
- `seats_total` (smallint)
- `seats_available` (smallint)
- `comment` (text, nullable)
- `status` (enum: draft/published/full/completed/cancelled)
- `created_at`, `updated_at`

Индексы:
- (`from_city`, `departure_at`)
- (`from_city`, `to_city`, `departure_at`)
- (`driver_id`, `status`)

### 6.4 bookings
- `id` (uuid, pk)
- `trip_id` (uuid, fk -> trips)
- `passenger_id` (uuid, fk -> users)
- `requested_seats` (smallint default 1)
- `status` (enum: requested/accepted/rejected/cancelled/completed)
- `rejection_reason` (text, nullable)
- `created_at`, `updated_at`
- `responded_at` (timestamp, nullable)

Ограничения:
- уникальность активной заявки: unique(`trip_id`, `passenger_id`) where status in ('requested','accepted')

### 6.5 route_subscriptions
- `id` (uuid, pk)
- `user_id` (uuid, fk -> users)
- `from_city` (text)
- `to_city` (text)
- `is_active` (bool default true)
- `created_at`

Индексы:
- (`from_city`, `to_city`, `is_active`)
- (`user_id`, `is_active`)

### 6.6 ratings
- `id` (uuid, pk)
- `trip_id` (uuid, fk -> trips)
- `from_user_id` (uuid, fk -> users)
- `to_user_id` (uuid, fk -> users)
- `score` (smallint check 1..5)
- `comment` (text, nullable)
- `created_at`

Ограничения:
- unique(`trip_id`, `from_user_id`, `to_user_id`)

### 6.7 notifications_log
- `id` (uuid, pk)
- `user_id` (uuid, fk -> users)
- `type` (text) — booking_requested/booking_accepted/subscription_match/etc.
- `payload` (jsonb)
- `sent_at` (timestamp)
- `status` (enum: queued/sent/failed)

### 6.8 conversation_states (если без Redis)
- `user_id` (uuid, pk)
- `state` (text)
- `payload` (jsonb)
- `updated_at`
- `expires_at`

---

## 7) NoSQL альтернатива (если MongoDB)

Коллекции:
- `users`
- `trips`
- `bookings`
- `subscriptions`
- `ratings`
- `notifications`
- `conversation_states`

Ключевая рекомендация:
- `trips` и `bookings` хранить раздельно (не встраивать все заявки в trip-документ), чтобы избежать горячих документов и сложных конкурентных обновлений.

---

## 8) Бизнес-правила и безопасность

1. Перед бронью пассажир видит:
   - `rating_avg`, `rating_count`, `member_since` водителя.
2. Водитель перед принятием видит аналогичную статистику пассажира.
3. Лимиты антиспама:
   - rate-limit на создание поездок и заявок,
   - cooldown на повторные заявки после отклонения.
4. Валидации:
   - дата поездки не в прошлом,
   - seats_available >= requested_seats,
   - driver не может бронировать свою же поездку.
5. Приватность:
   - контакты (телефон/username) раскрывать только после `accepted`.

---

## 9) План разработки (MVP Roadmap)

### Этап 0: Foundation (1 неделя)
- Выбор стека (например: Node.js + Telegraf + PostgreSQL + Redis).
- Базовый каркас, webhook, логирование, миграции.
- Модель users + onboarding + главное меню.

### Этап 1: Trips + Search (1–1.5 недели)
- FSM создания поездки водителем.
- Публикация и хранение trips.
- Поиск по городу и по маршруту.
- Пагинация карточек и просмотр деталей.

### Этап 2: Booking Workflow (1 неделя)
- Создание booking-запроса.
- Push водителю с inline `Принять/Отклонить`.
- Изменение статусов, пересчет мест, идемпотентность.
- Экран «Мои бронирования/поездки».

### Этап 3: Subscriptions + Notifications (0.5–1 неделя)
- CRUD подписок на маршрут.
- Matcher новых поездок с подписками.
- Отправка уведомлений и лог доставки.

### Этап 4: Ratings + Completion (1 неделя)
- Завершение поездки (авто/ручное).
- Взаимные оценки и агрегирование рейтинга.
- Вывод профиля и статистики.

### Этап 5: Hardening (0.5 недели)
- Ограничения, антиспам, обработка edge-cases.
- Нагрузочные тесты критичного пути.
- Метрики продуктовой воронки.

Итого MVP: **5–6 недель** небольшой командой (1 backend + 1 QA/part-time PM/Designer).

---

## 10) API/Handlers (минимальный контракт)

### Bot update handlers
- `/start`
- `callback_query` router
- `message` router (по активному FSM state)

### Domain commands
- `CreateTripCommand`
- `SearchTripsQuery`
- `RequestBookingCommand`
- `RespondBookingCommand`
- `CreateRouteSubscriptionCommand`
- `RateUserCommand`

### События (для очереди)
- `TripPublished`
- `BookingRequested`
- `BookingAccepted`
- `BookingRejected`
- `TripCompleted`
- `RatingSubmitted`

---

## 11) Метрики продукта

- Конверсия start → первая поездка/первая бронь.
- Time-to-booking (время до первого бронирования).
- Acceptance rate по заявкам.
- Completion rate поездок.
- Доля пользователей с повторными действиями (D7 retention).
- Средний рейтинг и распределение 1..5.

---

## 12) Краткий пример inline-ветки (booking)

1. Пассажир нажимает `booking:request:<trip_id>`.
2. Создаем `bookings(status=requested)` в транзакции.
3. Отправляем водителю сообщение с кнопками:
   - `booking:accept:<booking_id>`
   - `booking:reject:<booking_id>`
4. Водитель нажимает `accept`:
   - проверяем статус booking = requested,
   - проверяем seats_available,
   - ставим accepted, уменьшаем seats_available,
   - уведомляем пассажира.
5. Если мест не хватает — сообщение водителю «Недостаточно мест», пассажиру «Запрос не может быть подтвержден».

---

Этот документ можно использовать как основу для backlog в Jira/Linear и для проектирования первой версии БД/бота без избыточной сложности.

## 13) Как запустить

Ниже — историческая заметка из этапа проектирования. Актуальный запуск рабочей версии см. в разделе **14) Реальный запуск (текущая реализация)**.

### Что можно запустить прямо сейчас
1. Открыть документацию локально:
   ```bash
   cat README.md
   ```
2. Просматривать с нумерацией строк:
   ```bash
   cat -n README.md
   ```

### Как запустить MVP после реализации (рекомендованный шаблон)
Ниже минимальный runbook для команды разработки, когда код будет добавлен:

1. Поднять зависимости (PostgreSQL + Redis), например через Docker Compose.
2. Создать `.env`:
   - `BOT_TOKEN=<telegram bot token>`
   - `DATABASE_URL=postgres://...`
   - `REDIS_URL=redis://...`
   - `WEBHOOK_URL=https://<your-domain>/telegram/webhook`
3. Выполнить миграции БД.
4. Запустить приложение бота.
5. Проверить webhook и отправить `/start` в Telegram.

Пример целевых команд (после добавления кода):
```bash
docker compose up -d postgres redis
npm ci
npm run migrate
npm run dev
```

> Если хотите, следующим шагом могу добавить в репозиторий **рабочий каркас** (Node.js + Telegraf + PostgreSQL + Redis + Docker Compose), чтобы команда могла запустить MVP одной командой.

## 14) Реальный запуск (текущая реализация)

Теперь в репозитории есть рабочий код бота (`bot.py`) и слой БД (`db.py`) на SQLite.

### Быстрый старт
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# укажите BOT_TOKEN в .env
python bot.py
```

### Что реализовано в коде
- Главное inline-меню по MVP.
- Пошаговое создание поездки (6 шагов).
- Поиск поездок по городу отправления и по маршруту.
- Бронирование с push-уведомлением водителю и кнопками Принять/Отклонить.
- Раздел «Мои бронирования / Мои поездки».
- Подписки на маршруты и уведомления о новых поездках.
- Профиль + базовый рейтинг и оценка после завершения поездки.

### Ограничения текущей версии
- По умолчанию используется polling; для production поддерживается webhook mode через `BOT_MODE=webhook`.
- SQLite вместо PostgreSQL.
- Рейтинг после завершения реализован в базовом виде (кнопка на 5★ в MVP-демо).

### Тесты
```bash
pytest -q
```

## 15) Production readiness для 100k пользователей

Для стабильной работы под большой нагрузкой в проекте добавлены базовые production-практики:
- Режим запуска `BOT_MODE=webhook` (альтернатива polling) для горизонтального масштабирования.
- Параметры `WEBHOOK_URL`, `WEBHOOK_PATH`, `PORT` для деплоя за reverse proxy.
- В SQLite включены `WAL`, `busy_timeout`, индексы по маршрутам/бронированиям/подпискам.
- В поиске добавлены `LIMIT/OFFSET` для контролируемой пагинации.
- Команда `/health` для базовой проверки доступности бота.

### Рекомендуемый прод-стек (следующий шаг)
1. PostgreSQL (вместо SQLite) + миграции.
2. Redis для distributed rate-limit и shared FSM state.
3. 2+ инстанса бота за load balancer (webhook mode).
4. Отдельный worker для тяжёлых нотификаций и ретраев.
5. Мониторинг: Prometheus + Grafana + alerting.
