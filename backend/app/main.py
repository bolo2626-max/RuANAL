import json
import re
from collections import Counter
from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from .config import get_settings
from .db import get_db
from .schemas import ItemDetail, ItemList, Keyword, SimilarItem, Source, Tag
from fastapi.staticfiles import StaticFiles

legacy_router = APIRouter()


RUSSIAN_STOP_WORDS = {
    "а", "без", "более", "больше", "будет", "будто", "бы", "был", "была", "были", "было",
    "быть", "в", "вам", "вас", "вдруг", "ведь", "во", "вот", "впрочем", "все", "всегда",
    "всего", "всех", "всю", "вы", "где", "да", "даже", "два", "для", "до", "другой",
    "его", "ее", "ей", "ему", "если", "есть", "еще", "же", "за", "зачем", "здесь", "и",
    "из", "или", "им", "иногда", "их", "к", "как", "какая", "какой", "когда", "конечно",
    "кто", "куда", "ли", "лучше", "между", "меня", "мне", "много", "может", "можно",
    "мой", "моя", "мы", "на", "над", "надо", "наконец", "нас", "не", "него", "нее", "ней",
    "нельзя", "нет", "ни", "нибудь", "никогда", "ним", "них", "ничего", "но", "ну", "о",
    "об", "один", "он", "она", "они", "оно", "опять", "от", "перед", "по", "под", "после",
    "потом", "потому", "почти", "при", "про", "раз", "разве", "с", "сам", "свое", "свою",
    "себе", "себя", "сейчас", "со", "совсем", "так", "такой", "там", "тебя", "тем", "теперь",
    "то", "тогда", "того", "тоже", "только", "том", "тот", "три", "тут", "ты", "у", "уж",
    "уже", "хоть", "чего", "чей", "чем", "через", "что", "чтоб", "чтобы", "чуть", "эти",
    "этого", "этой", "этом", "этот", "эту", "я", "это", "как", "также", "которые", "который",
}
WORD_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁёІіЇїЄєҐґ]+")
URL_RE = re.compile(r"(?:https?://|www\.)\S+|t\.me/\S+", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
SERVICE_TAIL_RE = re.compile(
    r"(?:"
    r"подписаться(?:\s+на)?|подписывайтесь(?:\s+на)?|читать\s+нас|читайте\s+нас|"
    r"наш\s+telegram|наш\s+канал|telegram-канал|телеграм-канал|"
    r"t\.me/|https?://|подробнее|источник|следите\s+за\s+новостями"
    r")",
    re.IGNORECASE,
)
ENTITY_RE = re.compile(r"(?<![0-9A-Za-zА-Яа-яЁёІіЇїЄєҐґ])(?:[А-ЯЁІЇЄҐ][а-яёіїєґ]{2,}|[А-ЯЁІЇЄҐ]{2,})(?![0-9A-Za-zА-Яа-яЁёІіЇїЄєҐґ])")
SENTENCE_START_RE = re.compile(r"(?:^|[.!?…]\s+)([А-ЯЁІЇЄҐ][а-яёіїєґ]+|[А-ЯЁІЇЄҐ]{2,})")

TAG_BLACKLIST = {
    "подписывайтесь", "подписаться", "подписка", "читать", "читайте", "подробнее",
    "телеграм", "telegram", "канал", "канале", "канала", "ссылка", "ссылки",
    "новости", "новость", "материал", "материалы", "источник", "источники",
    "сообщение", "сообщения", "https", "http", "www", "сегодня", "завтра",
    "вчера", "также", "далее", "теперь", "сейчас",
    "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря", "января", "февраля", "марта", "апреля", "мая",
    "понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье",
    "года", "год", "день", "дней", "время", "раз", "уже",
    "сообщил", "сообщила", "сообщили", "сообщает", "сообщают", "заявил", "заявила", "заявили",
    "область", "области", "района", "район", "округ", "округа", "город", "города",
    "жители", "жителей", "человек", "людей", "работы", "работа", "данные", "информация",
    "новый", "новая", "новые", "первый", "первые",
    "задачи", "задача", "объектов", "объекты", "объект", "облачно",
    "сутки", "около", "течение", "данный", "данная", "данных",
    "результате", "территории", "территория", "районе", "ситуация",
    "ситуации", "месте", "место", "стороны", "сторона", "рамках",
    "уровень", "уровне", "власти", "власть",
    "может", "могут", "можно", "нужно", "должен", "должна", "должны",
    "будет", "будут", "стал", "стала", "стали",
    "объектов", "данные", "территории", "таврия", "таврию",
    "подписывайтесь", "подписаться", "подписка", "канал", "канала", "канале",
    "telegram", "телеграм", "читать", "читайте", "наш", "наша", "наше", "наши",
    "ваш", "ваша", "ваше", "ваши", "tme", "ru", "com", "org", "net", "saldo",
}
SHORT_ENTITY_WHITELIST = {"ООН", "НАТО", "США", "РФ", "ЕС", "ВСУ", "БПЛА", "ПВО", "КНР", "МВД", "ФСБ", "МЧС"}
MIN_TAG_COUNT = 5
WHITELIST_MIN_TAG_COUNT = 2
TAG_STOP_WORDS = RUSSIAN_STOP_WORDS | TAG_BLACKLIST


def _clean_text_for_tags(text: str) -> str:
    without_emails = EMAIL_RE.sub(" ", text)
    cleaned_lines = []
    for line in without_emails.splitlines():
        if SERVICE_TAIL_RE.search(line):
            continue
        cleaned_lines.append(line)
    without_service_tails = "\n".join(cleaned_lines)
    return URL_RE.sub(" ", without_service_tails)


def _normalize_tag_display(tag: str) -> str:
    upper_tag = tag.upper()
    if upper_tag in SHORT_ENTITY_WHITELIST:
        return upper_tag
    return tag


def _is_technical_tag(word: str) -> bool:
    return (
        word.startswith("http")
        or "://" in word
        or "t.me" in word
        or "@" in word
        or ".ru" in word
        or ".com" in word
        or ".org" in word
        or "/" in word
    )


def _is_allowed_word_tag(word: str) -> bool:
    return len(word) >= 4 and not _is_technical_tag(word) and word not in TAG_STOP_WORDS


def _is_sentence_start_blacklisted(text: str, start: int, value: str) -> bool:
    tag_key = value.lower()
    if tag_key not in TAG_STOP_WORDS:
        return False
    return any(match.start(1) == start and match.group(1).lower() == tag_key for match in SENTENCE_START_RE.finditer(text))


def _is_allowed_entity_tag(text: str, match: re.Match[str]) -> bool:
    value = match.group(0)
    key = value.lower()
    if key in TAG_STOP_WORDS or _is_technical_tag(key):
        return False
    if _is_sentence_start_blacklisted(text, match.start(), value):
        return False
    if value.isupper() and len(value) < 4 and value not in SHORT_ENTITY_WHITELIST:
        return False
    return True


def _meets_tag_count_threshold(tag: str, count: int) -> bool:
    if tag.upper() in SHORT_ENTITY_WHITELIST:
        return count >= WHITELIST_MIN_TAG_COUNT
    return count >= MIN_TAG_COUNT


def _parse_json(value: Any) -> Any:
    if value is None or not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def _row_dict(row: Any) -> dict[str, Any]:
    return dict(row._mapping)


@legacy_router.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@legacy_router.get("/api/sources", response_model=list[Source])
def get_sources(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.execute(text("""
        SELECT source_type, source_name, COUNT(*) AS count
        FROM content_items_ru
        GROUP BY source_type, source_name
        ORDER BY source_type ASC, source_name ASC
    """)).fetchall()
    return [_row_dict(row) for row in rows]


ITEM_LIST_COLUMNS = """
        id,
        source_type,
        source_name,
        title,
        LEFT(text, 300) AS text_preview,
        url,
        published_at,
        grouped_id,
        content_type,
        media_count
"""


def _items_filter_clause(params: dict[str, Any], keyword_mode: str | None = None) -> str:
    clauses: list[str] = []
    if params.get("source_name") is not None:
        clauses.append("source_name = :source_name")
    if params.get("source_type") is not None:
        clauses.append("source_type = :source_type")
    if params.get("date_from") is not None:
        clauses.append("published_at >= CONCAT(:date_from, ' 00:00:00')")
    if params.get("date_to") is not None:
        clauses.append("published_at < DATE_ADD(:date_to, INTERVAL 1 DAY)")
    if keyword_mode == "fulltext":
        clauses.append("MATCH(title, text) AGAINST(:keyword IN NATURAL LANGUAGE MODE)")
    elif keyword_mode == "like":
        clauses.append("(title LIKE :keyword_like OR text LIKE :keyword_like)")
    return " AND ".join(clauses) if clauses else "1 = 1"


def _fetch_items(db: Session, params: dict[str, Any], keyword_mode: str | None = None) -> list[Any]:
    relevance_select = ""
    relevance_order = ""
    if keyword_mode == "fulltext":
        relevance_select = ", MATCH(title, text) AGAINST(:keyword IN NATURAL LANGUAGE MODE) AS relevance"
        relevance_order = "relevance DESC, "
    return db.execute(text(f"""
        SELECT
        {ITEM_LIST_COLUMNS.rstrip()}
        {relevance_select}
        FROM content_items_ru
        WHERE {_items_filter_clause(params, keyword_mode)}
        ORDER BY {relevance_order}published_at DESC, id DESC
        LIMIT :limit OFFSET :offset
    """), params).fetchall()


@legacy_router.get("/api/items", response_model=list[ItemList])
def get_items(
    source_name: str | None = None,
    source_type: str | None = None,
    date_from: str | None = Query(default=None, description="Початкова дата у форматі YYYY-MM-DD"),
    date_to: str | None = Query(default=None, description="Кінцева дата у форматі YYYY-MM-DD"),
    keyword: str | None = Query(default=None, description="Ключове слово або тег для пошуку в тексті"),
    limit: int = Query(default=30, ge=1, le=30),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    clean_keyword = keyword.strip() if keyword else None
    params = {
        "source_name": source_name,
        "source_type": source_type,
        "date_from": date_from,
        "date_to": date_to,
        "keyword": clean_keyword,
        "keyword_like": f"%{clean_keyword}%" if clean_keyword else None,
        "limit": limit,
        "offset": offset,
    }
    if clean_keyword:
        rows = _fetch_items(db, params, "fulltext")
        if not rows:
            rows = _fetch_items(db, params, "like")
    else:
        rows = _fetch_items(db, params)
    return [_row_dict(row) for row in rows]


@legacy_router.get("/api/items/{item_id}", response_model=ItemDetail)
def get_item(item_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.execute(text("""
        SELECT
            id, source_type, source_name, title, text, url, media_json,
            media_count, published_at, fetched_at, grouped_id, metadata
        FROM content_items_ru
        WHERE id = :id
    """), {"id": item_id}).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Публікацію не знайдено")
    data = _row_dict(row)
    data["media_json"] = _parse_json(data.get("media_json"))
    data["metadata"] = _parse_json(data.get("metadata"))
    return data


@legacy_router.get("/api/items/{item_id}/similar", response_model=list[SimilarItem])
def get_similar_items(item_id: int, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    current = db.execute(text("""
        SELECT id, title, text, source_name, published_at, content_hash, grouped_id
        FROM content_items_ru
        WHERE id = :id
    """), {"id": item_id}).fetchone()
    if current is None:
        raise HTTPException(status_code=404, detail="Публікацію не знайдено")

    current_data = _row_dict(current)
    search_text = f"{current_data.get('title') or ''} {current_data.get('text') or ''}".strip()
    base_select = """
        SELECT id, source_type, source_name, title, LEFT(text, 300) AS text_preview,
               url, published_at, grouped_id, content_type, media_count
        FROM content_items_ru
    """

    if search_text:
        rows = db.execute(text("""
            SELECT id, source_type, source_name, title, LEFT(text, 300) AS text_preview,
                   url, published_at, grouped_id, content_type, media_count,
                   MATCH(title, text) AGAINST(:search_text IN NATURAL LANGUAGE MODE) AS relevance
            FROM content_items_ru
            WHERE id != :id
              AND MATCH(title, text) AGAINST(:search_text IN NATURAL LANGUAGE MODE)
            ORDER BY relevance DESC, published_at DESC
            LIMIT 20
        """), {"search_text": search_text, "id": item_id}).fetchall()
        if rows:
            return [_row_dict(row) for row in rows]

    fallback_queries = [
        ("content_hash", current_data.get("content_hash")),
        ("grouped_id", current_data.get("grouped_id")),
        ("source_name", current_data.get("source_name")),
    ]
    for column, value in fallback_queries:
        if not value:
            continue
        rows = db.execute(text(base_select + f"""
            WHERE {column} = :value AND id != :id
            ORDER BY published_at DESC, id DESC
            LIMIT 20
        """), {"value": value, "id": item_id}).fetchall()
        if rows:
            return [dict(_row_dict(row), relevance=None) for row in rows]

    rows = db.execute(text(base_select + """
        WHERE id != :id
        ORDER BY published_at DESC, id DESC
        LIMIT 20
    """), {"id": item_id}).fetchall()
    return [dict(_row_dict(row), relevance=None) for row in rows]


def _keyword_counts(rows: list[Any]) -> list[dict[str, Any]]:
    counter: Counter[str] = Counter()
    for row in rows:
        data = _row_dict(row)
        raw_text = f"{data.get('title') or ''} {data.get('text') or ''}".lower()
        words = WORD_RE.findall(raw_text)
        counter.update(word for word in words if _is_allowed_word_tag(word))
    return [{"word": word, "count": count} for word, count in counter.most_common(50)]


def _tag_counts(rows: list[Any]) -> list[dict[str, Any]]:
    word_counter: Counter[str] = Counter()
    entity_counter: Counter[str] = Counter()
    for row in rows:
        data = _row_dict(row)
        raw_text = _clean_text_for_tags(f"{data.get('title') or ''} {data.get('text') or ''}")
        words = WORD_RE.findall(raw_text.lower())
        word_counter.update(word for word in words if _is_allowed_word_tag(word))
        entity_counter.update(match.group(0) for match in ENTITY_RE.finditer(raw_text) if _is_allowed_entity_tag(raw_text, match))

    entity_keys = {tag.lower() for tag in entity_counter}
    tags_by_key: dict[str, dict[str, Any]] = {}
    for tag, count in word_counter.items():
        if tag.lower() not in entity_keys and _meets_tag_count_threshold(tag, count):
            tags_by_key[tag.lower()] = {"tag": _normalize_tag_display(tag), "count": count, "type": "word"}
    for tag, count in entity_counter.items():
        if _meets_tag_count_threshold(tag, count):
            tags_by_key[tag.lower()] = {"tag": _normalize_tag_display(tag), "count": count, "type": "entity"}

    return sorted(tags_by_key.values(), key=lambda entry: (-entry["count"], entry["tag"].lower()))[:80]


def _get_keywords(where_clause: str, db: Session) -> list[dict[str, Any]]:
    rows = db.execute(text(f"""
        SELECT title, text
        FROM content_items_ru
        WHERE {where_clause}
    """)).fetchall()
    return _keyword_counts(rows)


@legacy_router.get("/api/keywords/daily", response_model=list[Keyword])
def get_daily_keywords(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _get_keywords("published_at >= CURDATE() AND published_at < DATE_ADD(CURDATE(), INTERVAL 1 DAY)", db)


@legacy_router.get("/api/keywords/five-days", response_model=list[Keyword])
def get_five_days_keywords(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _get_keywords("published_at >= DATE_SUB(NOW(), INTERVAL 5 DAY)", db)


def _get_tags(where_clause: str, db: Session) -> list[dict[str, Any]]:
    rows = db.execute(text(f"""
        SELECT title, text
        FROM content_items_ru
        WHERE {where_clause}
    """)).fetchall()
    return _tag_counts(rows)


@legacy_router.get("/api/tags/daily", response_model=list[Tag])
def get_daily_tags(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _get_tags("published_at >= CURDATE() AND published_at < DATE_ADD(CURDATE(), INTERVAL 1 DAY)", db)


@legacy_router.get("/api/tags/five-days", response_model=list[Tag])
def get_five_days_tags(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _get_tags("published_at >= DATE_SUB(NOW(), INTERVAL 5 DAY)", db)


def create_app(config=None) -> FastAPI:
    """Construct an import-safe app; persistent stores are opened on startup only."""
    from contextlib import asynccontextmanager
    import hmac

    from fastapi import Request, Response
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, ConfigDict, Field
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from .auth import AuthStore, COOKIE_NAME, get_actor, require_editor
    from .workflow.routes import router as workflow_router
    from .workflow.store import WorkflowStore
    from .workflow.models import Event, Message
    from sqlalchemy import select
    # Import the additive models before WorkflowStore creates the shared schema.
    # Original observations remain in workflow.Message/Claim; there is no second
    # source database and old comparison assessments are not reinterpreted.
    from .casework import models as casework_models
    from .casework.routes import router as casework_router
    from .casework.store import CaseworkStore
    from .articles.routes import router as articles_router
    from .articles.store import ArticleStore
    from .ai_review import models as ai_review_models
    from .ai_review.collector import CollectorIntake
    from .ai_review.provider import AiReviewEngine
    from .ai_review.routes import router as ai_review_router
    from .ai_review.store import AiReviewStore

    current = config or get_settings()

    @asynccontextmanager
    async def lifespan(application):
        CollectorIntake.validate_storage_settings(current)
        application.state.workflow = WorkflowStore(current)
        # A known-password demo must not open an existing working observation
        # store just because an operator changed one environment flag. Check
        # before creating/opening the authentication store or serving requests.
        if current.demo_mode:
            with application.state.workflow._transaction() as session:
                has_working_data = (session.scalar(select(Message.id).where(Message.synthetic.is_(False)).limit(1)) is not None
                                    or session.scalar(select(Event.id).where(Event.synthetic.is_(False)).limit(1)) is not None)
            if has_working_data:
                application.state.workflow.close()
                raise RuntimeError("Навчальний режим не може відкрити сховище з робочими матеріалами. Використайте окрему навчальну базу.")
        application.state.auth = AuthStore(current)
        application.state.casework = CaseworkStore(application.state.workflow)
        application.state.articles = ArticleStore(application.state.workflow, application.state.casework)
        application.state.ai_review = AiReviewStore(application.state.workflow, application.state.casework, AiReviewEngine(current))
        application.state.collector = CollectorIntake(current, application.state.workflow, application.state.casework)
        try:
            yield
        finally:
            application.state.ai_review.close()
            application.state.collector.close()
            workflow = application.state.workflow
            if hasattr(workflow, "close"):
                workflow.close()
            elif hasattr(workflow, "engine"):
                workflow.engine.dispose()

    application = FastAPI(title="RuANAL — редакційний API", version="0.4.0", lifespan=lifespan,
                          docs_url="/docs" if current.demo_mode else None,
                          redoc_url=None, openapi_url="/openapi.json" if current.demo_mode else None)
    application.state.settings = current

    @application.middleware("http")
    async def protect_delivery(request: Request, call_next):
        path = request.url.path
        protected = path.startswith("/api/") or path.startswith(("/media_ru", "/media_ua"))
        public = path in ("/api/health", "/api/config", "/api/login")
        try:
            if protected and request.method != "OPTIONS":
                origin = request.headers.get("origin")
                self_origin = f"{request.url.scheme}://{request.url.netloc}"
                allowed_origins = set(current.cors_origin_list) | {self_origin}
                if origin and request.method not in ("GET", "HEAD") and origin not in allowed_origins:
                    raise HTTPException(403, "Цей запит надійшов із недозволеного сайту")
                if not public:
                    actor, csrf = request.app.state.auth.session(request.cookies.get(COOKIE_NAME))
                    request.state.actor = actor
                    request.state.csrf_token = csrf
                    journalist_path = path.startswith("/api/journalist/") or path in ("/api/session", "/api/logout")
                    if not journalist_path and actor.role != "editor":
                        raise HTTPException(403, "Доступно лише редактору")
                    if current.demo_mode and path.startswith(("/api/items", "/api/sources", "/api/tags/", "/api/keywords/", "/media_ru", "/media_ua")):
                        raise HTTPException(403, "Робочі потоки та їхні медіа недоступні з навчальним доступом. Використайте закритий робочий режим.")
                    if request.method not in ("GET", "HEAD", "OPTIONS"):
                        supplied = request.headers.get("x-csrf-token", "")
                        if not hmac.compare_digest(supplied.encode(), csrf.encode()):
                            raise HTTPException(403, "Не вдалося перевірити безпеку запиту. Оновіть сторінку й повторіть дію.")
            response = await call_next(request)
        except HTTPException as error:
            response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
        if protected or "text/html" in response.headers.get("content-type", ""):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    # CORS wraps the access guard as well, so denials have consistent browser behavior.
    application.add_middleware(CORSMiddleware, allow_origins=current.cors_origin_list,
                               allow_credentials=True, allow_methods=["GET", "POST", "PUT", "OPTIONS"],
                               allow_headers=["Content-Type", "X-CSRF-Token"])

    def validation_message(error):
        # Keep machine-readable type/location and validation rules unchanged.
        # Do not echo input or English framework prose into the interface.
        kind = error["type"]
        messages = {
            "missing": "Заповніть це поле.",
            "extra_forbidden": "Це поле не підтримується.",
            "string_type": "Укажіть текст.",
            "string_too_short": "Текст закороткий. Доповніть поле.",
            "string_too_long": "Текст задовгий. Скоротіть поле.",
            "string_pattern_mismatch": "Поле містить недопустимі символи.",
            "int_type": "Укажіть ціле число.",
            "int_parsing": "Укажіть ціле число.",
            "int_from_float": "Укажіть ціле число без дробової частини.",
            "float_type": "Укажіть число.",
            "float_parsing": "Укажіть число.",
            "bool_type": "Укажіть логічне значення.",
            "bool_parsing": "Укажіть логічне значення.",
            "list_type": "Укажіть список значень.",
            "dict_type": "Укажіть набір полів зі значеннями.",
            "model_attributes_type": "Перевірте структуру полів запиту.",
            "model_type": "Перевірте структуру полів запиту.",
            "literal_error": "Виберіть одне з дозволених значень.",
            "enum": "Виберіть одне з дозволених значень.",
            "too_short": "Додайте потрібні елементи до списку.",
            "too_long": "Список містить забагато елементів.",
            "greater_than": "Значення має бути більшим за дозволену нижню межу.",
            "greater_than_equal": "Значення нижче за дозволену межу.",
            "less_than": "Значення має бути меншим за дозволену верхню межу.",
            "less_than_equal": "Значення вище за дозволену межу.",
            "json_invalid": "Не вдалося прочитати JSON. Перевірте формат запиту.",
            "finite_number": "Укажіть скінченне число.",
        }
        return messages.get(kind, "Перевірте значення цього поля.")

    @application.exception_handler(RequestValidationError)
    async def safe_validation_error(request, error):
        return JSONResponse({"detail": "Перевірте дані запиту", "errors": [
            {"loc": e["loc"], "msg": validation_message(e), "type": e["type"]} for e in error.errors()
        ]}, status_code=422, headers={"Cache-Control": "no-store"})

    @application.exception_handler(StarletteHTTPException)
    async def localized_http_error(request, error):
        standard = {"Not Found": "Сторінку або матеріал не знайдено.",
                    "Method Not Allowed": "Ця дія не підтримується за вказаною адресою.",
                    "Unauthorized": "Увійдіть у свій обліковий запис.",
                    "Forbidden": "Доступ закрито.",
                    "Bad Request": "Перевірте дані запиту."}
        detail = standard.get(error.detail, error.detail) if isinstance(error.detail, str) else error.detail
        return JSONResponse({"detail": detail}, status_code=error.status_code, headers=error.headers)

    @application.exception_handler(Exception)
    async def safe_server_error(request, error):
        # The outer server error middleware may run after the access middleware
        # unwinds. Keep its response private and never serialize an exception.
        return JSONResponse({"detail": "Сервіс тимчасово недоступний. Спробуйте пізніше."},
                            status_code=500, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    class LoginInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        username: str = Field(min_length=1, max_length=80)
        password: str = Field(min_length=1, max_length=512)

    class AccessInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        username: str = Field(min_length=1, max_length=80)

    def session_document(actor, csrf):
        return {"user": {"username": actor.username, "role": actor.role},
                "demo_mode": current.demo_mode, "csrf_token": csrf}

    @application.get("/api/config")
    def public_config():
        return {"demo_mode": current.demo_mode, "casework_enabled": True, "ai_review_enabled": True, "lease_seconds": current.lease_seconds,
                "renew_seconds": current.renew_seconds, "check_timeout_seconds": current.check_timeout_seconds}

    @application.post("/api/login")
    def login(payload: LoginInput, request: Request, response: Response):
        client = request.client.host if request.client else "unknown"
        token, actor, csrf = request.app.state.auth.login(payload.username, payload.password, client)
        old = request.cookies.get(COOKIE_NAME)
        if old:
            try:
                previous, _ = request.app.state.auth.session(old)
                request.app.state.auth.revoke(previous)
            except HTTPException:
                pass
        response.set_cookie(COOKIE_NAME, token, max_age=current.session_seconds, httponly=True,
                            secure=current.secure_cookie, samesite="lax", path="/")
        return session_document(actor, csrf)

    @application.get("/api/session")
    def session(request: Request):
        return session_document(get_actor(request), request.state.csrf_token)

    @application.post("/api/logout")
    def logout(request: Request, response: Response):
        request.app.state.auth.revoke(get_actor(request))
        response.delete_cookie(COOKIE_NAME, path="/", secure=current.secure_cookie, httponly=True, samesite="lax")
        return {"status": "signed_out"}

    @application.post("/api/editor/access/revoke")
    def revoke_access(payload: AccessInput, request: Request):
        actor = require_editor(request)
        if actor.username == payload.username:
            raise HTTPException(409, "Щоб завершити власний сеанс, натисніть «Вийти»")
        count = request.app.state.auth.revoke_user(payload.username, actor.username)
        return {"status": "disabled", "revoked_sessions": count}

    @application.post("/api/editor/access/restore")
    def restore_access(payload: AccessInput, request: Request):
        actor = require_editor(request)
        request.app.state.auth.restore_user(payload.username, actor.username)
        return {"status": "restored"}

    application.include_router(workflow_router)
    application.include_router(casework_router)
    application.include_router(articles_router)
    application.include_router(ai_review_router)
    application.include_router(legacy_router)
    for route, directory in (("/media_ru", current.media_ru_dir), ("/media_ua", current.media_ua_dir)):
        if directory and Path(directory).is_dir():
            application.mount(route, StaticFiles(directory=directory), name=route.lstrip("/"))
    # A built frontend can be served on the same origin. The shell contains no source data.
    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend.is_dir():
        application.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return application


app = create_app()
