# OWASP API: проверка 4 декабря 2026

Основа: [OWASP API Security Top 10 — 2023](https://api-security.owasp.org/editions/2023/en/0x11-t10/).
Отметка означает наличие конкретной меры и проверки. Это не сертификат
полного покрытия категории; оставшиеся инфраструктурные меры указаны отдельно.

## 1. CORS

- [x] `Settings.cors_allowed_origins`, максимум 50 явных HTTP(S) origin.
- [x] `CORSMiddleware`: GET/POST/PATCH/DELETE/OPTIONS,
  Authorization/Content-Type; credentials настраиваются отдельно.
- [x] Wildcard отклоняется при любых credentials; конфигурация разработки
  находится в `.env.example`.
- [x] Разрешённый preflight получает 200 и свой origin, запрещённый — 400
  без разрешающего origin. Неразрешённые метод/заголовок также получают 400.
  Проверки: `tests/test_security_api.py`.

## 2. Размеры и длины

- [x] `core/middleware.py`: тело ограничено 1 MiB по умолчанию,
  сверх лимита — 413 до вызова маршрута и зависимостей. Максимальная настройка
  — 16 MiB. Проверяется фактическая сумма байтов, а не только Content-Length.
- [x] Проверены поток без Content-Length, заниженный Content-Length,
  объявленный большой размер и точная граница; некорректная длина — 400.
- [x] Все строковые поля транспортных Pydantic-схем имеют max_length,
  включая email, password, reset/refresh/access token, timezone и ответы.
  Пароли ограничены 128 символами; входные opaque-токены — 512.
- [x] `/questions/list`: limit 1–100, offset 0–10000, по умолчанию 50/0;
  SQL LIMIT/OFFSET и максимум 100 элементов в схеме ответа.
  Списковых полей во входных JSON-схемах сейчас нет.
- [x] Проверки: `tests/test_security_api.py`,
  `tests/questions/test_pagination.py`.

## 3. Заголовки и логи

- [x] Все HTTP-ответы приложения получают nosniff, DENY, no-referrer.
  Production дополнительно получает HSTS max-age=31536000.
- [x] `/auth/*`, `/users/*`, `/admin*` получают Cache-Control: no-store.
- [x] Middleware удаляет Server/X-Powered-By; `python -m core.run`
  отключает заголовок Server, добавляемый самим Uvicorn.
- [x] Security/CORS расположены снаружи стандартного middleware ошибок;
  проверены ответы 200/404/413/422/500 и preflight.
- [x] Приложение не пишет тело, Authorization, query string, токены или
  пароли в логи. Необработанные ошибки возвращают общий 500 и логируются
  без текста исключения. Входные значения удалены из транспортных
  ошибок валидации 422.
- [x] Проверки: `tests/test_security_api.py`; через живой Swagger подтверждены
  202, no-store, security-заголовки и отсутствие Server.

## 4. Запрос сброса

- [x] `RequestPasswordReset`, `secrets.token_urlsafe(32)` и SHA-256;
  наружу возвращается одинаковый 202 для известного и неизвестного email.
- [x] Таблица `password_reset_tokens`: только хеш, expires_at, consumed_at;
  используется существующая миграция `d1f6b2a84c90`.
- [x] Новая ссылка инвалидирует предыдущие; создание сериализуется
  блокировкой строки пользователя, в том числе для первого запроса.
- [x] Порт `PasswordResetEmailSender`, заглушка до подключения доставки
  (`EMAIL_DELIVERY=stub`); тестовый адаптер сохраняет письмо только в памяти.
  Production требует SMTP с STARTTLS. Ошибка доставки не меняет HTTP-ответ
  и логируется без email, ссылки и текста SMTP-исключения.
- [x] `POST /auth/password-reset/request`; ссылка строится только из
  настроенного URL, без Host/URL клиента. Production требует HTTPS.
- [x] Проверки API: `tests/auth/test_auth_api.py`; отправки:
  `tests/auth/test_password_reset_email_sender.py`.

## 5. Подтверждение сброса

- [x] `ConfirmPasswordReset` (совместимый alias `ResetPassword`): поиск
  по хешу под FOR UPDATE, проверка срока/использования/пользователя.
- [x] Валидация пароля и Argon2id в рабочем потоке; срок повторно
  проверяется при атомарном использовании токена после хеширования.
- [x] Смена пароля, consumed_at и отзыв всех refresh-токенов пользователя
  фиксируются одной транзакцией; ошибка откатывает изменения.
- [x] `POST /auth/password-reset/confirm`; успех, повтор, истечение срока,
  неизвестный токен, слабый пароль, новая ссылка и вход новым паролем.
- [x] Проверен отзыв двух независимых refresh-сессий после сброса;
  access-токены действуют до обычного истечения срока (по умолчанию 15 минут).
- [x] Проверки: `tests/auth/test_auth_api.py`,
  `tests/auth/test_password_reset_atomicity.py`,
  `tests/auth/test_transaction_failures.py`.

## 6. Секреты и зависимости

- [x] Production не стартует с коротким/шаблонным JWT-ключом;
  отдельный subprocess с ENVIRONMENT=production подтвердил отказ запуска.
- [x] JWT/SMTP/database credentials обёрнуты в SecretStr; repr/JSON и
  сообщения ошибок Settings скрывают исходные значения. SQL-параметры
  приложения скрываются через hide_parameters=True.
- [x] `.env` исключён из Git; `.env.example` явно разрешён и обновлён.
  Реальные production-секреты передаются через хранилище секретов среды.
- [x] `pip-audit` включён в dev-зависимости и описание проверок README.
- [x] Проверено 83 пакета окружения разработки и 34 пакета точного
  production-export с хешами:
  известных уязвимостей не обнаружено; исключений/ignore-vuln нет.
  `pip` обновлён с 25.2 до 26.3 при установке инструмента.
- [x] `uv.lock` фиксирует зависимости, `requirements.txt` повторно
  экспортирован из него вместо расходившегося ручного списка.

## 7. Итоговые проверки

- [x] pytest с настоящей отдельной PostgreSQL и миграциями: 169 passed.
- [x] Ruff и mypy: без ошибок, mypy проверил 139 файлов.
- [x] pip-audit окружения и requirements.txt с --require-hashes --disable-pip.
- [x] Production с шаблонным ключом отвергнут без вывода ключа.
- [x] Проверены запросы с паролями и токенами, no-store и безопасные логи.
- [x] Swagger открыт в браузере; `/auth/password-reset/request` выполнен,
  получен 202 и проверены фактические заголовки живого Uvicorn.
- [x] Полный путь request → confirm → повторный confirm → старый/новый
  пароль → отзыв refresh проверен интеграционным API-тестом.
- [ ] Полный интерактивный сценарий смены пароля через Swagger:
  ввод и отправку нового пароля пользователь выполняет самостоятельно.

Для повторения интерактивной проверки запустите приложение с отдельной
тестовой БД и тестовым EmailSender либо SMTP-приёмником. В `/docs`
зарегистрируйте тестового пользователя, войдите и сохраните refresh-токен.
Выполните request, получите ссылку из тестового письма, отправьте token и
new_password через confirm. Проверьте: первый confirm — 200, повтор — 401,
старый пароль — 401, новый — 200, сохранённый refresh — 401.
Заглушка намеренно не выводит ссылку в консоль и API.

## Соответствие категориям OWASP и границы проверки

- API1 — доступ к своему профилю определяется проверенным JWT subject:
  `users/presentation/dependencies.py`, `tests/users/test_get_profile.py`.
- API2 — Argon2id, проверка JWT, ротация refresh и одноразовый сброс:
  `auth/`, тесты положительных/отрицательных сценариев.
- API3 — явные схемы ответов без password hash, extra=forbid для записи,
  редактирование только display_name/timezone. Тесты профиля и admin access.
- API4 — закрыты размеры тела/полей и неограниченная выдача списка.
  Лимиты частоты, соединений, времени чтения и параллельного Argon2
  остаются задачей reverse proxy/распределённого limiter; здесь не проверены.
- API5 — создание вопросов и SQLAdmin требуют admin;
  `tests/users/test_admin_access.py`.
- API6 — одноразовые reset-ссылки и общий ответ затрудняют злоупотребление.
  Квоты reset/login/register по IP и аккаунту, защита от массовой отправки
  и антибот-контроль ещё не реализованы.
- API7 — API не принимает URL для серверного fetch; reset URL и SMTP
  задаются оператором. При добавлении внешних HTTP-интеграций нужна новая оценка.
- API8 — реализованы CORS, заголовки, проверка production-секретов,
  secure/same-site admin cookie, лимиты и общий ответ 500.
  HTTPS, доверенные proxy headers и скрытие Server на самом прокси нужно
  проверить в развёрнутой среде; Python middleware не управляет ими.
- API9 — текущий инвентарь: `/auth/{register,login,refresh,logout}`, два
  `/auth/password-reset/*`, `/users/me` (GET/PATCH/DELETE),
  `/questions/{list,today,create/}`, `/admin`, `/docs`, `/redoc`, `/openapi.json`.
  Инвентарь и доступ к документации на внешнем ingress ещё требуют проверки.
- API10 — внешних HTTP API сейчас нет; SMTP имеет timeout=10 и STARTTLS.
  Ответы/входные данные будущих внешних интеграций нужно валидировать отдельно.

Следовательно, перечисленные меры дня реализованы, но API4/API6 и проверку
production-инфраструктуры нельзя считать полностью закрытыми этим коммитом.
