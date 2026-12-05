# APNs для напоминаний Olea

В Compose сейчас работает `LoggingPushProvider`. `PushProvider` принимает цель
с платформой и окружением и возвращает `delivered`, `invalid_token` или
`temporary_error`. Заглушка пишет идентификатор события и исход. Для ручной
проверки исход можно изменить через `PUSH_LOGGING_RESULT` у worker.

## Ключ и JWT

В Apple Developer создайте ключ APNs и получите файл `.p8`, Key ID и Team ID.
Задайте `APNS_KEY_ID`, `APNS_TEAM_ID`, `APNS_TOPIC` (Bundle ID приложения) и
`APNS_PRIVATE_KEY_PATH`. Храните `.p8` в менеджере секретов и монтируйте
его в worker только для чтения. В конфигурации хранится путь к файлу.
Значения JWT и ключа исключаются из журналов и сообщений брокера.

Будущий адаптер подписывает JWT алгоритмом **ES256**. В заголовке передаёт
`alg` и `kid`, в claims — `iss` (Team ID) и `iat` (секунды Unix UTC).
Переиспользует JWT внутри пула HTTP/2. Apple требует обновлять его не чаще
одного раза за 20 минут и не реже одного раза за 60 минут. Целевой интервал
45 минут оставляет запас до истечения. Пулы разделяются по окружению и
учётным данным Apple. [Token-based connection to APNs](https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns)

## Запрос HTTP/2

Окружение регистрации устройства определяет хост. Для `sandbox` используется
`api.sandbox.push.apple.com:443`, для `production` — `api.push.apple.com:443`.
Передача идёт по HTTP/2 с TLS 1.2 или новее. [Sending notification requests to APNs](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns)

```http
POST /3/device/<hexadecimal-device-token>
authorization: bearer <provider-jwt>
apns-topic: <app-bundle-id>
apns-push-type: alert
apns-priority: 5
content-type: application/json
```

```json
{
  "aps": {
    "alert": {
      "title": "Your daily Olea reminder",
      "body": "Take a moment to write in your journal."
    }
  }
}
```

Для напоминания передавайте `apns-expiration` с конечным UTC-сроком события.
Стабильный `apns-collapse-id` длиной до 64 байт позволяет APNs объединять
повторные уведомления. Токен устройства в HTTP-пути требует маскирования
в HTTP-клиенте и прокси. Задача и payload содержат только данные напоминания,
которые допустимо показывать на заблокированном экране.

## Ответы и действия

| HTTP / `reason` | Действие адаптера и outbox |
| --- | --- |
| `200` | `delivered`. APNs принял запрос, подтверждение на устройстве имеет отдельную семантику. |
| `400` / `BadDeviceToken` | Сверить хост с окружением регистрации. Для корректно маршрутизированного токена вернуть `invalid_token` и удалить эту версию регистрации. |
| `410` / `Unregistered` | Вернуть `invalid_token`, если APNs `timestamp` относится к текущей регистрации. Сохранить более новую регистрацию. |
| `429` / `TooManyRequests` | Повторить с задержкой и backoff в пределах срока напоминания. |
| `500`, `503` | Apple рекомендует повторить после 15 минут. Если срок напоминания меньше, завершить событие по истечению. |
| `429` / `TooManyProviderTokenUpdates`, `403` / `ExpiredProviderToken` | Исправить обновление JWT и повторить с пригодным токеном в пределах срока события. |
| Ошибки topic, авторизации или payload | Исправить конфигурацию или запрос перед повтором. Токен устройства сохранить. |

Типы ответов и правила повторов основаны на рекомендациях Apple. Для реального
адаптера задержку по категории ответа нужно передать в outbox, поскольку
заглушка сейчас использует интервалы 5, 10 и 20 секунд. [Handling notification responses from APNs](https://developer.apple.com/documentation/usernotifications/handling-notification-responses-from-apns)

## Граница надёжности outbox

Тик фиксирует событие в PostgreSQL до публикации письма. Ключ
`(user_id, local_date)` объединяет повторные тики. Worker блокирует событие
через `FOR UPDATE SKIP LOCKED`, фиксирует успешно обработанные регистрации
и повторяет временные сбои с ограничением в четыре попытки на событие.
Отключение напоминаний переводит ожидающие события в `skipped` с причиной
`notifications_disabled`. После внешнего принятия push и сбоя до коммита
возможна повторная отправка. Для APNs уменьшить видимые дубли помогает
`apns-collapse-id`.
