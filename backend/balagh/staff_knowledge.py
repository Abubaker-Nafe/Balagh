# Knowledge Base routes for authorized search, version upload/review/activation and staff/public source pages.
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select, update

from balagh.jenin_embeddings import E5_VERSION
from balagh.jenin_sync_jobs import JENIN_SYNC
from balagh.knowledge_ingestion import MODEL_VERSION
from balagh.knowledge_models import (
    CorpusChunk,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeIngestionJob,
    KnowledgeVersion,
)
from balagh.knowledge_parser import MAX_FILE_BYTES, DocumentRejected, clean_text
from balagh.knowledge_retrieval import (
    MAX_QUESTION_LENGTH,
    get_source,
)
from balagh.models import (
    DEMO_MUNICIPALITY,
    Department,
    MunicipalAudit,
    Municipality,
    StaffUser,
    TelegramJob,
)
from balagh.municipal_ai import municipal_ai_features
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    get_page_reviewer,
    get_reviewer,
    require_action,
    scoped_department,
    templates,
    verify_csrf,
)
from balagh.staff_accounts import admin_change
from balagh.staff_agent_jobs import (
    PolicyPassage,
    PolicySearchResult,
    finish_staff_agent,
    queue_staff_agent,
    run_policy_search,
    staff_agent_run,
)
from balagh.staff_policy import (
    get_staff_sources,
    search_staff_sources,
    staff_policy_excerpt,
    staff_policy_guidance,
)

router = APIRouter(prefix="/staff/knowledge")
public_router = APIRouter(prefix="/knowledge")
DOCUMENT_TYPES = {
    "pdf": {"application/pdf"},
    "txt": {"text/plain"},
    "md": {"text/plain", "text/markdown", "text/x-markdown"},
}


def require_knowledge(request: Request) -> None:
    if not request.app.state.knowledge_base_enabled:
        raise HTTPException(status_code=404, detail="Knowledge Base is unavailable.")


# Enforce staff permission and the municipal search switch before search or source access.
def require_policy_search(request: Request, session: DatabaseSession, reviewer: StaffUser):
    require_knowledge(request)
    require_action(reviewer, "search_knowledge")
    features = municipal_ai_features(
        session, reviewer.municipality_id, request.app.state.municipal_ai_settings_enabled,
    )
    if not features.staff_policy_search:
        raise HTTPException(status_code=403, detail="Policy search is paused by your municipality.")


def knowledge_scope(request: Request, session: DatabaseSession, reviewer: StaffUser) -> dict:
    qa_municipality = request.app.state.jenin_policy_municipality or DEMO_MUNICIPALITY
    municipality_name = session.get_one(Municipality, reviewer.municipality_id).name
    qa_municipality_row = session.get(Municipality, qa_municipality)
    return {
        "municipality_name": municipality_name,
        "qa_municipality_name": qa_municipality_row.name if qa_municipality_row else qa_municipality,
        "serves_telegram_qa": reviewer.municipality_id == qa_municipality,
    }


# Fetch a document inside the Administrator's municipality, optionally locking it for changes.
def admin_document(session: DatabaseSession, reviewer: StaffUser, document_id: int, *, lock=False):
    query = select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id,
        KnowledgeDocument.municipality_id == reviewer.municipality_id,
        KnowledgeDocument.deleted_at.is_(None),
    )
    document = session.scalar(query.with_for_update() if lock else query)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


# Validate supported document format and upload size before creating a version.
def valid_upload(file: UploadFile) -> tuple[str, str, bytes]:
    try:
        name = clean_text(PurePosixPath((file.filename or "").replace("\\", "/")).name)
    except DocumentRejected:
        raise HTTPException(status_code=422, detail="Enter a valid file name.") from None
    file_type = PurePosixPath(name).suffix.casefold().lstrip(".")
    if len(name) > 180 or file_type not in DOCUMENT_TYPES:
        raise HTTPException(status_code=422, detail="Choose a PDF, UTF-8 text, or Markdown file.")
    if file.content_type not in DOCUMENT_TYPES[file_type] | {None, "application/octet-stream"}:
        raise HTTPException(status_code=422, detail="The file type does not match its extension.")
    data = file.file.read(MAX_FILE_BYTES + 1)
    if not data or len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=422, detail="Upload a nonempty file of at most 5 MiB.")
    return name, file_type, data


def audit_change(session, reviewer, document, action, before, after) -> None:
    session.add(MunicipalAudit(
        municipality_id=document.municipality_id, actor_id=reviewer.id, action=action,
        subject_id=document.id, before=before, after=after,
    ))


# Store a fresh immutable document version and its durable ingestion job.
def enqueue_version(
    session, reviewer, document, upload, *,
    access_scope: str, department_id: int | None, reindex_of: int | None = None,
) -> KnowledgeVersion:
    name, file_type, data = upload
    number = session.scalar(
        select(func.max(KnowledgeVersion.number)).where(KnowledgeVersion.document_id == document.id)
    ) or 0
    version = KnowledgeVersion(
        document_id=document.id, municipality_id=document.municipality_id,
        access_scope=access_scope, department_id=department_id,
        number=number + 1, file_name=name, file_type=file_type, file_bytes=data,
        file_sha256=sha256(data).hexdigest(), uploaded_by=reviewer.id, embedding_model=MODEL_VERSION,
    )
    session.add(version)
    session.flush()
    session.add(KnowledgeIngestionJob(version_id=version.id))
    audit_change(session, reviewer, document, "knowledge_version_added", {}, {
        "version": version.number, "scope": access_scope, "department_id": department_id,
        "file_sha256": version.file_sha256, "reindex_of": reindex_of,
    })
    return version


@router.get("/search")
def knowledge_search(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_policy_search(request, session, reviewer)
    return templates.TemplateResponse(request, "knowledge_search.html", {
        "reviewer": reviewer, **knowledge_scope(request, session, reviewer),
    })


# Validate the question and enqueue a scoped search, returning a result location.
@router.post("/search")
def search_sources(
    request: Request, session: DatabaseSession, reviewer: Reviewer,
    csrf_token: Annotated[str, Form()],
    question: Annotated[str, Form(min_length=1, max_length=MAX_QUESTION_LENGTH)],
    fragment: bool = False,
):
    require_policy_search(request, session, reviewer)
    verify_csrf(request, csrf_token)
    if request.app.state.staff_agent_jobs_enabled or fragment:
        job = queue_staff_agent(session, reviewer, "staff_policy", question)
        if not request.app.state.staff_agent_jobs_enabled:
            # Preserve the synchronous search mode while providing a scoped run
            # reference that the assistant can reload after navigation.
            result = run_policy_search(session, reviewer, question, request.app.state.jenin_policy_municipality, None)
            job.state, job.attempts, job.sent_at = "sent", 1, datetime.now(UTC)
            finish_staff_agent(session, job, result)
        job_id = job.id
        session.commit()
        suffix = "?fragment=true" if fragment else ""
        return RedirectResponse(f"/staff/knowledge/search/runs/{job_id}{suffix}", status_code=303)
    sources = search_staff_sources(session, question, reviewer, request.app.state.jenin_policy_municipality)
    answer = staff_policy_excerpt(question, sources)
    guidance = staff_policy_guidance(question, sources) if answer is None else None
    return templates.TemplateResponse(request, "knowledge_search.html", {
        "reviewer": reviewer, "question": question, "sources": sources,
        "answers": [answer or guidance] if answer or guidance else [],
        "answer_status": "answered" if answer else "partial" if guidance else "abstained",
        **knowledge_scope(request, session, reviewer),
    })


# Revalidate the requesting staff scope and every saved citation before rendering the answer.
@router.get("/search/runs/{job_id:int}")
def policy_search_run(
    request: Request, session: DatabaseSession, job_id: int, fragment: bool = False,
):
    # A background fetch must not set the sign-in return destination to an
    # earlier user's run when a session expires or the user signs out.
    reviewer = get_reviewer(request, session) if fragment else get_page_reviewer(request, session)
    require_policy_search(request, session, reviewer)
    job = staff_agent_run(session, reviewer, "staff_policy", job_id)
    sources = []
    answers = []
    answer_status = None
    selection_unavailable = False
    saved_request = job.payload.get("input")
    question = saved_request.get("question") if isinstance(saved_request, dict) else None
    if not isinstance(question, str):
        question = None
    if job.state == "sent":
        result = PolicySearchResult.model_validate(job.payload["result"])
        sources = get_staff_sources(session, result.sources, reviewer, request.app.state.jenin_policy_municipality)
        by_id = {source.chunk_id: source for source in sources}
        passages = result.passages
        if not passages and result.cited_source and result.excerpt:
            passages = [PolicyPassage(chunk_id=result.cited_source, excerpt=result.excerpt)]
        # Render every citation only if the complete selected context is still
        # active, authorized for this staff member, and matches the source.
        if all(item.chunk_id in by_id and item.excerpt in by_id[item.chunk_id].content for item in passages):
            answers = [(item.excerpt, by_id[item.chunk_id]) for item in passages]
        answer_status = (result.answer_status or "answered") if answers else "abstained"
        selection_unavailable = result.selection_unavailable
    template = "policy_search_result.html" if fragment else "knowledge_search.html"
    return templates.TemplateResponse(request, template, {
        "reviewer": reviewer, "job": job, "question": question, "sources": sources, "answers": answers,
        "answer_status": answer_status, "selection_unavailable": selection_unavailable,
        **knowledge_scope(request, session, reviewer),
    })


@router.get("/sources/{chunk_id:int}")
def staff_source(request: Request, session: DatabaseSession, reviewer: PageReviewer, chunk_id: int):
    require_policy_search(request, session, reviewer)
    sources = get_staff_sources(session, [chunk_id], reviewer, request.app.state.jenin_policy_municipality)
    if not sources:
        raise HTTPException(status_code=404, detail="Source not found.")
    return templates.TemplateResponse(request, "knowledge_source.html", {"reviewer": reviewer, "source": sources[0]})


# Return a public source only when it is active in the configured citizen Q&A municipality.
@public_router.get("/sources/{chunk_id:int}")
def public_source(request: Request, session: DatabaseSession, chunk_id: int):
    require_knowledge(request)
    municipality = request.app.state.jenin_policy_municipality or DEMO_MUNICIPALITY
    source = get_source(session, chunk_id, municipality=municipality)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    return templates.TemplateResponse(request, "knowledge_public_source.html", {"source": source})


@router.get("")
def document_list(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_knowledge(request)
    require_action(reviewer, "administer")
    documents = session.execute(
        select(KnowledgeDocument, Department.name, KnowledgeVersion.number, KnowledgeVersion.access_scope)
        .outerjoin(KnowledgeVersion, (KnowledgeVersion.document_id == KnowledgeDocument.id)
                   & (KnowledgeVersion.status == "active"))
        .outerjoin(Department, KnowledgeVersion.department_id == Department.id)
        .where(KnowledgeDocument.municipality_id == reviewer.municipality_id, KnowledgeDocument.deleted_at.is_(None))
        .order_by(KnowledgeDocument.title, KnowledgeDocument.id)
    ).all()
    departments = session.scalars(
        select(Department).where(Department.municipality_id == reviewer.municipality_id).order_by(Department.name)
    ).all()
    job = None
    if (request.app.state.staff_agent_jobs_enabled
            and request.app.state.jenin_policy_municipality == reviewer.municipality_id):
        job = session.scalar(select(TelegramJob).where(
            TelegramJob.kind == JENIN_SYNC,
            TelegramJob.payload["scope"]["municipality_id"].astext == reviewer.municipality_id,
        ).order_by(TelegramJob.id.desc()).limit(1))
    return templates.TemplateResponse(
        request, "knowledge_documents.html", {
            "reviewer": reviewer, "documents": documents, "departments": departments, "job": job,
            **knowledge_scope(request, session, reviewer),
        },
    )


@router.post("")
def create_document(
    request: Request, session: DatabaseSession, reviewer: Reviewer,
    csrf_token: Annotated[str, Form()], title: Annotated[str, Form(min_length=1, max_length=160)],
    access_scope: Annotated[Literal["public", "internal"], Form()],
    file: Annotated[UploadFile, File()], department_id: Annotated[int, Form(ge=0)] = 0,
):
    require_knowledge(request)
    admin_change(request, session, reviewer, csrf_token)
    try:
        title = clean_text(title)
    except DocumentRejected:
        title = ""
    if not title:
        raise HTTPException(status_code=422, detail="Enter a document title.")
    if department_id:
        scoped_department(session, reviewer, department_id)
    upload = valid_upload(file)
    document = KnowledgeDocument(municipality_id=reviewer.municipality_id, title=title)
    session.add(document)
    session.flush()
    enqueue_version(session, reviewer, document, upload, access_scope=access_scope, department_id=department_id or None)
    href = f"/staff/knowledge/{document.id}"
    session.commit()
    return RedirectResponse(href, status_code=303)


@router.get("/{document_id:int}")
def document_detail(request: Request, session: DatabaseSession, reviewer: PageReviewer, document_id: int):
    require_knowledge(request)
    require_action(reviewer, "administer")
    document = admin_document(session, reviewer, document_id)
    versions = session.execute(
        select(KnowledgeVersion, KnowledgeIngestionJob, Department.name)
        .join(KnowledgeIngestionJob, KnowledgeIngestionJob.version_id == KnowledgeVersion.id)
        .outerjoin(Department, KnowledgeVersion.department_id == Department.id)
        .where(KnowledgeVersion.document_id == document.id)
        .order_by(KnowledgeVersion.number.desc())
    ).all()
    active_number = next((version.number for version, _, _ in versions if version.status == "active"), 0)
    departments = session.scalars(
        select(Department).where(Department.municipality_id == reviewer.municipality_id).order_by(Department.name)
    ).all()
    return templates.TemplateResponse(
        request, "knowledge_document.html", {
            "reviewer": reviewer, "document": document, "versions": versions,
            "active_number": active_number, "departments": departments, "latest": versions[0][0],
        "corpus_version": versions[0][0].embedding_model == E5_VERSION,
        },
    )


# Show indexed extracted sections for Admin review prior to activation.
@router.get("/{document_id:int}/versions/{version_number:int}")
def preview_version(
    request: Request, session: DatabaseSession, reviewer: PageReviewer, document_id: int, version_number: int,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    require_knowledge(request)
    require_action(reviewer, "administer")
    document = admin_document(session, reviewer, document_id)
    chunks = session.scalars(
        select(KnowledgeChunk).join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeChunk.version_id)
        .where(KnowledgeVersion.document_id == document_id, KnowledgeVersion.number == version_number)
        .order_by(KnowledgeChunk.position).offset(offset).limit(21)
    ).all()
    if not chunks:
        raise HTTPException(status_code=404, detail="No indexed text was found for this version.")
    provenance = {}
    if chunks[0].embedding_model == E5_VERSION and request.app.state.jenin_rag_enabled:
        provenance = {
            record.chunk_id: record for record in session.scalars(select(CorpusChunk).where(
                CorpusChunk.municipality_id == reviewer.municipality_id,
                CorpusChunk.chunk_id.in_([chunk.id for chunk in chunks[:20]]),
            ))
        }
    return templates.TemplateResponse(request, "knowledge_preview.html", {
        "reviewer": reviewer, "document": document, "version_number": version_number,
        "chunks": chunks[:20], "offset": offset, "more": len(chunks) > 20, "provenance": provenance,
    })


@router.post("/{document_id:int}/versions")
def replace_document(
    request: Request, session: DatabaseSession, reviewer: Reviewer, document_id: int,
    csrf_token: Annotated[str, Form()], file: Annotated[UploadFile, File()],
    access_scope: Annotated[Literal["public", "internal"] | None, Form()] = None,
    department_id: Annotated[int | None, Form(ge=0)] = None,
):
    require_knowledge(request)
    admin_change(request, session, reviewer, csrf_token)
    document = admin_document(session, reviewer, document_id, lock=True)
    latest = session.scalar(
        select(KnowledgeVersion).where(KnowledgeVersion.document_id == document_id)
        .order_by(KnowledgeVersion.number.desc()).limit(1)
    )
    if latest is not None and latest.embedding_model == E5_VERSION:
        raise HTTPException(status_code=409, detail="Synchronize Jenin corpus edits from the local worker.")
    if department_id:
        scoped_department(session, reviewer, department_id)
    enqueue_version(
        session, reviewer, document, valid_upload(file), access_scope=access_scope or latest.access_scope,
        department_id=latest.department_id if department_id is None else department_id or None,
    )
    session.commit()
    return RedirectResponse(f"/staff/knowledge/{document_id}", status_code=303)


# Validate version state, concurrency and public-release approval before changing activation or indexing.
@router.post("/{document_id:int}/actions")
def change_document(
    request: Request, session: DatabaseSession, reviewer: Reviewer, document_id: int,
    csrf_token: Annotated[str, Form()],
    action: Annotated[Literal["activate", "deactivate", "reindex", "delete"], Form()],
    active_number: Annotated[int, Form(ge=0)], version_number: Annotated[int, Form(ge=1)] = 1,
    confirmed: Annotated[bool, Form()] = False,
):
    require_knowledge(request)
    admin_change(request, session, reviewer, csrf_token)
    document = admin_document(session, reviewer, document_id, lock=True)
    versions = KnowledgeVersion.document_id == document.id
    active = session.scalar(select(KnowledgeVersion).where(versions, KnowledgeVersion.status == "active"))
    if (active.number if active else 0) != active_number:
        raise HTTPException(status_code=409, detail="The active version changed. Refresh the document.")
    if action == "delete":
        if not confirmed:
            raise HTTPException(status_code=422, detail="Confirm permanent removal of document content.")
        version_ids = select(KnowledgeVersion.id).where(versions)
        # Same lock order as the worker. Completed job history stays, but any
        # intermediate extracted content must be removed with the source.
        session.execute(update(KnowledgeIngestionJob).where(
            KnowledgeIngestionJob.version_id.in_(version_ids),
            KnowledgeIngestionJob.state.in_(("pending", "running")),
        ).values(state="cancelled", extracted=None, lease_token=None, lease_until=None))
        session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.version_id.in_(version_ids)))
        session.execute(update(KnowledgeVersion).where(versions).values(status="deleted", file_bytes=None))
        document.deleted_at = datetime.now(UTC)
        audit_change(session, reviewer, document, "knowledge_deleted", {"active_version": active_number}, {})
        session.commit()
        return RedirectResponse("/staff/knowledge", status_code=303)

    version = session.scalar(select(KnowledgeVersion).where(versions, KnowledgeVersion.number == version_number))
    if version is None:
        raise HTTPException(status_code=404, detail="Document version not found.")
    if action == "reindex":
        if version.embedding_model == E5_VERSION:
            raise HTTPException(status_code=409, detail="Re-index Jenin corpus versions from the local worker.")
        if version.status not in ("ready", "active", "retired", "failed"):
            raise HTTPException(status_code=409, detail="Re-index a processed version or upload a replacement.")
        enqueue_version(
            session, reviewer, document, (version.file_name, version.file_type, version.file_bytes),
            access_scope=version.access_scope, department_id=version.department_id, reindex_of=version.number,
        )
    elif action == "activate":
        allowed = (
            version.status == "ready" and request.app.state.jenin_rag_enabled
            if version.embedding_model == E5_VERSION
            else version.status in ("ready", "retired") and version.embedding_model == MODEL_VERSION
        )
        if not allowed:
            raise HTTPException(status_code=409, detail="Only a ready version with the current model can be activated.")
        if version.access_scope == "public" and not confirmed:
            raise HTTPException(status_code=422, detail="Confirm that this version is approved for public release.")
        if active:
            active.status = "retired"
            session.flush()
        version.status = "active"
        audit_change(session, reviewer, document, "knowledge_activated", {"active_version": active_number}, {
            "active_version": version.number, "public_approved": version.access_scope == "public",
        })
    else:
        if active is None or active.id != version.id:
            raise HTTPException(status_code=409, detail="Choose the active version to deactivate.")
        active.status = "retired"
        audit_change(session, reviewer, document, "knowledge_deactivated", {"active_version": active_number}, {})
    session.commit()
    return RedirectResponse(f"/staff/knowledge/{document_id}", status_code=303)
