"""Role-specific routing; ownership and source checks remain server-side."""
from fastapi import APIRouter, Depends, Request
from ..auth import Actor, get_actor, require_editor
from ..workflow.routes import _call
from ..workflow.schemas import VersionAction
from .schemas import ArticleCreate, ArticleLease, ArticleRebase, ArticleRegenerate, ArticleReview, ArticleUpdate

router = APIRouter(prefix="/api", tags=["article-authoring"])


def _store(request):
    return request.app.state.articles


@router.get("/journalist/articles")
@router.get("/editor/articles", dependencies=[Depends(require_editor)])
def articles(request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).list, actor)


@router.post("/journalist/articles")
@router.post("/editor/articles", dependencies=[Depends(require_editor)])
def create_article(body: ArticleCreate, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).create, **body.model_dump(), actor=actor)


@router.get("/journalist/articles/{article_id}")
@router.get("/editor/articles/{article_id}", dependencies=[Depends(require_editor)])
def article(article_id: str, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).get, article_id, actor)


@router.put("/journalist/articles/{article_id}")
@router.put("/editor/articles/{article_id}", dependencies=[Depends(require_editor)])
def save(article_id: str, body: ArticleUpdate, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).save, article_id, expected_version=body.expected_version,
                 document=body.model_dump(exclude={"expected_version"}), actor=actor)


@router.post("/journalist/articles/{article_id}/submit")
@router.post("/editor/articles/{article_id}/submit", dependencies=[Depends(require_editor)])
def submit(article_id: str, body: VersionAction, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).submit, article_id, **body.model_dump(), actor=actor)


@router.post("/journalist/articles/{article_id}/regenerate")
@router.post("/editor/articles/{article_id}/regenerate", dependencies=[Depends(require_editor)])
def regenerate(article_id: str, body: ArticleRegenerate, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).regenerate, article_id, **body.model_dump(), actor=actor)


@router.post("/journalist/articles/{article_id}/rebase")
@router.post("/editor/articles/{article_id}/rebase", dependencies=[Depends(require_editor)])
def rebase(article_id: str, body: ArticleRebase, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).rebase, article_id, **body.model_dump(), actor=actor)


@router.post("/journalist/articles/{article_id}/lease")
@router.post("/editor/articles/{article_id}/lease", dependencies=[Depends(require_editor)])
def lease(article_id: str, body: ArticleLease, request: Request, actor: Actor = Depends(get_actor)):
    return _call(_store(request).renew, article_id, **body.model_dump(), actor=actor)


@router.post("/editor/articles/{article_id}/review")
def review(article_id: str, body: ArticleReview, request: Request, actor: Actor = Depends(require_editor)):
    return _call(_store(request).review, article_id, **body.model_dump(), actor=actor)


@router.post("/editor/articles/{article_id}/approve")
def approve(article_id: str, body: VersionAction, request: Request, actor: Actor = Depends(require_editor)):
    return _call(_store(request).approve, article_id, **body.model_dump(), actor=actor)


@router.get("/editor/articles/{article_id}/history")
def history(article_id: str, request: Request, actor: Actor = Depends(require_editor)):
    return _call(_store(request).history, article_id, actor)
