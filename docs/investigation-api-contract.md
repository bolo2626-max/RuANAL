# API разбора утверждений и журналистского материала

Контракт новой итерации RuANAL. Реализация:
[casework/routes.py](../backend/app/casework/routes.py),
[casework/schemas.py](../backend/app/casework/schemas.py),
[articles/routes.py](../backend/app/articles/routes.py),
[articles/schemas.py](../backend/app/articles/schemas.py).
Существующие API технического пилота сохранены отдельно.

## Общие правила

Все пути ниже имеют префикс `/api`. Используется серверная cookie-сессия;
изменяющие запросы передают выданный при входе `X-CSRF-Token`. Ответы закрытого
интерфейса имеют `Cache-Control: no-store`. Права проверяются на сервере,
в том числе для прямых запросов к исходникам, медиа и прежним API reader.

В операциях изменения `expected_version` — последняя полученная
`working_version`. Конкурирующее изменение возвращает `409`; клиент должен
загрузить актуальную версию и явно повторить решение. Новое редакционное
состояние повышает счётчик. Номер опубликованного снимка может пропускать
значения и отличается от текущего рабочего счётчика после публикации.

Модели входа ограничивают длины и количество элементов, отклоняют лишние поля.
Клиент не может подменить имя источника, поток, дату публикации или цепочку
происхождения через редактирование разбора. Эти поля берутся из неизменяемых
исходных наблюдений.

| HTTP | Значение |
| --- | --- |
| `401` | Сессия отсутствует или истекла |
| `403` | Недостаточно прав либо класс выдачи закрывает личный просмотр |
| `404` | Сущность или опубликованная версия недоступна |
| `409` | Конфликт рабочего счётчика, ключа повторения или опубликованной версии |
| `410` | Разбор отозван; дальнейшая выдача его зависимых материалов закрыта |
| `422` | Неверные поля, ссылки на основания или неполная редакционная проверка |
| `503` | Адаптер подготовки текста недоступен |

Ошибки предметной логики обычно имеют форму
`{"detail":{"code":"...","message":"..."}}`; ошибки валидации FastAPI
и входа могут иметь другую форму `detail`.

## Редакторская лента и начало разбора

| Метод и путь | Вход | Результат |
| --- | --- | --- |
| `GET /editor/casework/feed` | Query: `stream=ru` или `ua`, необязательный `q` | `{items, synthetic, source_status}`; исходные сообщения, утверждения и связанные разборы |
| `POST /editor/casework/demo/import` | `{stage:"initial"}` или `{stage:"late"}` | Лента и результат импорта; только при явном деморежиме |
| `GET /editor/cases` | — | `{items}` редакторских разборов |
| `POST /editor/cases/from-message` | `{message_id,idempotency_key,create_separate:false}` | `{case,created,requires_choice,suggestions}` |
| `GET /editor/cases/{id}` | — | Редакторская детализация разбора |

`source_status` отдельно сообщает адаптер, количество сообщений, время импорта
и `live_verified`. Доступность учебного адаптера не означает проверенное
подключение рабочих источников.

Повторное начало с того же сообщения возвращает существующий разбор. Если
найден подходящий разбор, ответ содержит `case:null`, `requires_choice:true`
и предложения `{id,title,reason}`. Новая независимая сущность создаётся после
явного `create_separate:true`. Предложения не объединяют разборы автоматически.

## Связи, доказательства и выпуск разбора

Все операции этой таблицы доступны редактору. Они возвращают обновлённую
редакторскую детализацию.

| Метод и путь | Тело |
| --- | --- |
| `POST /editor/cases/{id}/search` | `{expected_version}` |
| `POST /editor/cases/{id}/links` | `{expected_version,message_id,kind,reason}` |
| `POST /editor/cases/{id}/links/{link_id}` | `{expected_version,status,kind,reason}` |
| `PUT /editor/cases/{id}/draft` | `{expected_version,...draft}` |
| `POST /editor/cases/{id}/approve` | `{expected_version}` |
| `POST /editor/cases/{id}/publish` | `{expected_version,idempotency_key}` |
| `POST /editor/cases/{id}/revoke` | `{expected_version,reason}` |

Ручное добавление связи требует `reason`, создаёт предложение со статусом
`pending` и не подтверждает принадлежность материала. Оно позволяет включить
сообщение, которое алгоритм не нашёл. Повторный поиск также только предлагает
связи. Отклонение исключает связанные основания из активного черновика,
удаляя утверждения, у которых не осталось источников; исходник и предыдущие
редакторские состояния сохраняются в истории. Повторное открытие связи
создаёт непроверенные предложения заново.

Редакторская детализация содержит:

```text
id, title, origin_stream, working_version,
draft_status, approved_version, published_version, publication_status,
draft, messages, links, history, related_cases
```

Связь содержит `id`, `message_id`, `kind`, `status`, `reason`, `signals`
и сведения о решении. Независимые значения:

| Область | Допустимые значения |
| --- | --- |
| Тип связи `kind` | `about_event`, `reused_media`, `narrative` |
| Решение по связи `status` | `pending`, `confirmed`, `rejected`, `uncertain` |
| Вывод по утверждению `verdict` | `unverified`, `supported`, `refuted`, `unsupported`, `insufficient` |
| Отношение доказательства `relation` | `supports`, `contradicts`, `context`, `inconclusive` |
| Проверка материала `checks.*.status` | `unreviewed`, `confirmed`, `inconclusive` |
| Класс выдачи `delivery_class` | `PERSONAL_SUMMARY`, `MANAGED_REMOTE`, `EDITOR_ONLY` |

`unsupported` означает «не подтверждено имеющимися основаниями»,
`insufficient` — «недостаточно данных», `refuted` — отдельный вывод
с противоречащим доказательством и объяснением. Совпадение текста или медиа
не меняет эти выводы автоматически.

Структура `draft`:

```text
{
  title, summary, location, event_at,
  context_limitations, unknowns, delivery_class,
  claims: [{
    id, text, source_claim_ids,
    verdict, explanation, limitations, next_step,
    evidence_links: [{evidence_id, relation, explanation}]
  }],
  evidence: [{
    id, message_id, kind, locator, summary, limitations,
    checks: {
      origin: {status, note}, location: {status, note},
      time: {status, note}, integrity: {status, note}
    }
  }]
}
```

`context_limitations` и `unknowns` — строки. `event_at` — ISO 8601 с часовым
поясом либо `null`: неизвестная дата не заменяется временем получения.
`evidence.kind`: `source_text`, `video_description`, `document`,
`image_description`, `other`. `locator` обозначает фрагмент, таймкод или
страницу; наличие поля само по себе не означает просмотра реального файла.

Для новых сущностей клиент использует временные идентификаторы
`new_claim_...` и `new_evidence_...`. Сервер выдаёт `cc_...` и `ev_...`,
переписывает ссылки между ними. Существующие идентификаторы должны принадлежать
этому разбору. Уже существующее доказательство нельзя перепривязать к другому
исходному сообщению.

Утверждение версии требует заполненной сводки и утверждений с объяснениями,
подтверждённых связей использованных источников и допустимых ссылок на
доказательства. Для `supported` и `refuted` требуется соответственно
`supports` или `contradicts` с объяснением. Для непроверенных и неразрешённых
выводов нужны ограничения или следующий шаг; для подтверждённой проверки
материала нужна заметка. Эти проверки обеспечивают полноту записи, а оценку
истинности и достаточности доказательства делает редактор.

Утверждение сохраняет конкретный неизменяемый снимок. Публикация — отдельная
операция. Новые сообщения, решения и черновые правки не изменяют ранее
опубликованный снимок. Позднее уточнение требует нового утверждения и выпуска.

## Разрешённая журналистская проекция

| Метод и путь | Вход | Результат |
| --- | --- | --- |
| `GET /journalist/cases` | — | `{items,synthetic}`; только доступные опубликованные проекции |
| `GET /journalist/cases/{id}` | — | `{case,lease}` |
| `POST /journalist/cases/{id}/lease` | `{revision}` | `{lease}` либо отказ |

`case` строится по явному списку разрешённых полей:

```text
id, revision, title, summary, origin_stream, location, event_at,
context_limitations, unknowns, delivery_class, synthetic,
approved_at, approved_by, published_at, publication_count, chain_count,
claims: [{
  id, text, verdict, explanation, limitations, next_step,
  attributions: [{
    source_name, stream, published_at, chain_id,
    reporting_role, material_relation
  }],
  evidence_summaries: [{
    id, relation, summary, limitations, source_name, stream,
    published_at, locator, checks, explanation, material_relation
  }]
}],
timeline: [{
  id, source_name, stream, published_at, received_at, event_at,
  relation_type, material_relation, chain_ids, summary
}]
```

Идентификаторы утверждений, доказательств и элементов хронологии непрозрачны
(`cc_`, `ev_`, `tl_`). Исходные `message_id`, `source_claim_ids`, полные тексты,
закрытые URL, редакционные черновики и внутренняя история сюда не входят.
Разрешённые сводки и заметки проверок входят в утверждаемый снимок, поэтому
редактор отвечает за их формулировку.

`reporting_role` различает `assertion`, `reprint`, `translation`, `citation`,
`correction`, `unknown`. Это происхождение конкретного тезиса, а не позиция
всего потока. `material_relation` — тип связи с эпизодом. В хронологии
`relation_type` обозначает роль публикации; туда включаются только источники
утверждённых сведений, со сводками из утверждённого снимка.

`publication_count` считает включённые сообщения, `chain_count` — известные
цепочки происхождения утверждений. Одна публикация может содержать несколько
разных цепочек тезисов. Эти числа не являются количеством независимых
свидетелей и не вычисляют уверенность.

Личный интерфейс получает только `PERSONAL_SUMMARY`. Для остальных классов
возвращается `403`. Отзыв даёт `410`. Замена опубликованной версии даёт `409`
на продлении разрешения старой версии. `lease` содержит срок и параметры
проверки текущего просмотра; успешный прошлый ответ не разрешает читать
отозванную версию через новый запрос.

## Журналистские материалы

Перечисленные пути существуют и под `/journalist/articles`, и под
`/editor/articles`. Журналист видит только свои материалы; редактор — все.
Проверка владельца действует также при прямом обращении по идентификатору.

| Метод и путь после префикса роли | Тело | Результат |
| --- | --- | --- |
| `GET /articles` | — | `{items,generator_status}` |
| `POST /articles` | `{case_id,case_revision,idempotency_key}` | `{article,lease}` |
| `GET /articles/{id}` | — | `{article,lease}` |
| `PUT /articles/{id}` | `{expected_version,...document}` | `{article,lease}` |
| `POST /articles/{id}/submit` | `{expected_version}` | `{article,lease}` |
| `POST /articles/{id}/regenerate` | `{expected_version,idempotency_key}` | Новый отдельный материал: `{article,lease}` |
| `POST /articles/{id}/rebase` | `{expected_version,case_revision}` | `{article,lease}` |
| `POST /articles/{id}/lease` | `{revision,case_revision}` | `{lease}` |

В разрешении статьи `revision` — её `working_version`, а `case_revision` —
актуальная опубликованная версия основания. Клиент передаёт оба значения.
Изменение любого из них требует повторной загрузки и проверки.

`document`:

```text
{
  title, title_basis: [case_claim_id],
  lead, lead_basis: [case_claim_id],
  blocks: [{id, heading, text, basis_claim_ids: [case_claim_id]}]
}
```

Идентификаторы разделов уникальны и не совпадают с зарезервированными
`title` и `lead`. Основания ссылаются только на утверждения выбранного
опубликованного снимка. Каждому разделу нужны допустимые основания
перед редакционным утверждением.

Основные поля `article`:

```text
id, title, case_id, source_revision, current_case_revision,
working_version, revision, review_status, basis_status,
approved_version, effective_approved, owner, created_at, updated_at,
synthetic, variant_of, generator, generator_status,
document, reviews, source_snapshot, history, review_note
```

`reviews` индексируется ключами `title`, `lead` и идентификаторами блоков;
содержит `status`, `note` и сведения о редакторской проверке. `source_snapshot`
— разрешённая версия основания, не исходные наблюдения. Журналистская
`history` содержит метаданные `{version,source_revision,action,actor,at,note}`,
без прежних тел черновиков.

`review_note` возвращает последнее обращённое к автору замечание редактора
из действий проверки или запроса правок. Явное сохранение пустого замечания
при проверке очищает текущее поле, не удаляя прежние записи истории.
Замечания доступны в `history[].note` и сохраняются после авторского сохранения. Это обратная
связь по материалу, а не закрытые заметки редакторского разбора.

### Подготовка текста и повторная проверка

Текущий `generator_status`:

```json
{
  "adapter": "approved-projection-template-v1",
  "mode": "test_template",
  "live_model_connected": false,
  "message": "Черновик составлен по шаблону из утверждённых сведений. ИИ для написания текста здесь не используется."
}
```

Составитель получает только актуальную опубликованную проекцию, повторно
ограниченную явным списком полей. Он не получает исходные сообщения, будущий
черновик, закрытые URL или доступ к внешнему поиску. Текст сохраняет выводы,
атрибуцию и неопределённость; пересказ не оформляется как выдуманная цитата.

Сохранение авторской правки снимает проверки изменённых разделов и возвращает
материал в `draft`. `regenerate` создаёт другой материал с `variant_of`,
оставляя ручной текст прежнего варианта. Повторение команды с тем же ключом
не создаёт ещё одну копию. Ошибка составителя не перезаписывает готовый текст.

`review_status`: `draft`, `in_review`, `changes_requested`, `approved`.
`basis_status`: `current`, `recheck_required`, `access_blocked`.
Утверждённый разбор не утверждает статью автоматически.

Редакторские операции:

| Метод и путь | Тело |
| --- | --- |
| `POST /editor/articles/{id}/review` | `{expected_version,reviews:[{section_id,status,note}],decision,note}` |
| `POST /editor/articles/{id}/approve` | `{expected_version}` |
| `GET /editor/articles/{id}/history` | —; полные сохранённые версии только редактору |

`status` проверки: `reviewed` или `needs_review`.
`decision`: `review` или `changes_requested`. Для `reviewed` нужно непустое
обоснование раздела; возврат на правку требует общего замечания автору.
Утверждение разрешено только редактору для `in_review`, после проверки всех
разделов с обоснованиями, при допустимых ссылках и актуальном основании.

Новый неопубликованный черновик разбора не меняет основание статьи. Новая
опубликованная версия переводит его в `recheck_required`: исторический
`review_status` может остаться `approved`, но `effective_approved` становится
`false`, новое утверждение блокируется. Пока разбор разрешён, прежний текст
и прежний снимок основания доступны с предупреждением. `rebase` сохраняет
авторский текст, обновляет снимок, сбрасывает проверки и статус в черновик.
Исчезнувшие ссылки на утверждения нужно исправить до повторного утверждения.

Отзыв или ограничение основания закрывает журналисту получение и изменение
зависимых материалов, включая новый вариант и продление просмотра. Их нет
в его списке, поэтому заголовки не остаются в выдаваемых сниппетах. Редактору
доступна архивная история; утвердить материал с закрытым основанием нельзя.
Экспорт, отправка в CMS и внешняя публикация не реализованы.
