# Verify reviewed corpus sync, local hybrid retrieval, source scope, cited Telegram FAQ replies and durable recovery.
import json
import re
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from math import hypot

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from balagh.groq import GroqClient
from balagh.jenin_answers import (
    ANSWER_FIELD,
    ANSWER_MODEL,
    EXCERPT_VERSION,
    LOOKUP_FIELD,
    JeninAnswers,
)
from balagh.jenin_corpus import Section, passage_chunks, read_document
from balagh.jenin_embeddings import E5_LIMIT, E5_VERSION
from balagh.jenin_ingestion import synchronize_corpus
from balagh.jenin_retrieval import load_sources, query_vector, rank_sources
from balagh.jenin_sync_jobs import JENIN_SYNC, run_jenin_sync
from balagh.knowledge_models import (
    CorpusChunk,
    CorpusDocument,
    CorpusSource,
    KnowledgeChunk,
    KnowledgeVersion,
)
from balagh.knowledge_telegram import NO_PUBLIC_SOURCE
from balagh.models import (
    Department,
    Municipality,
    ProviderRequest,
    StaffUser,
    TelegramJob,
)
from balagh.provider_usage import GroqUsage
from balagh.telegram import TelegramError
from balagh.triage.embeddings import EmbeddingUnavailable
from balagh.website_links import WebsiteLinks
from balagh.worker import claim_next, configure_jenin, deliver_next
from test_knowledge import (
    FixtureKnowledgeEmbeddings,
    change,
    finish_indexing,
    txt,
    upload,
)
from test_staff import csrf, seed_staff, sign_in
from test_worker import FakeTelegram

SITE = "https://municipality.example.test/services"
TODAY = date(2026, 12, 13)
QUESTIONS = (
    ("انقطاع المياه", "انقطاع المياه يؤخذ عنه موقع الشارع ووقت البداية."),
    ("إنارة الشوارع", "إنارة الشوارع تتطلب معرفة رقم عمود الإنارة."),
    ("رخصة بناء", "رخصة بناء تحتاج إلى مخطط موقع في هذا المثال التجريبي."),
    ("جمع النفايات", "جمع النفايات التجريبي يعتمد على جدول موثق للموقع."),
)


# Deterministic token/count vectors isolate retrieval logic from live model availability.
class FixtureE5:
    def __init__(self):
        self.calls = []

    def offsets(self, value):
        return [item.span() for item in re.finditer(r"\S+", value)]

    def length(self, kind, value):
        assert kind in ("query", "passage")
        return len(self.offsets(value)) + 4

    def encode(self, kind, texts):
        self.calls.append((kind, list(texts)))
        vectors = []
        for text in texts:
            features = [0.0] * 384
            for word in text.split():
                features[int(sha256(word.encode()).hexdigest()[:8], 16) % 384] += 1
            vectors.append([value / hypot(*features) for value in features])
        return vectors


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"jenin_rag_enabled": True, "groq_usage_enabled": True})


def write_reviews(root, path, *, source="official", audience="citizen", end="2099-01-01"):
    file = root / "config" / "section_reviews.json"
    reviews = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    reviews[path.name] = {
        section.key: {
            "source_id": source, "source_url": SITE, "section_sha256": section.digest, "audience": audience,
            "checked_on": "2000-01-01", "valid_until": end,
        } for section in read_document(path).sections
    }
    file.write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "documents").mkdir()
    (tmp_path / "config" / "00_sources.md").write_text(
        "## Source Registry\n"
        f"| official | مكتب البلدية التجريبي | {SITE} | OFFICIAL | ACTIVE |\n"
        f"| paused | قسم غير متاح | {SITE} | OFFICIAL | UNAVAILABLE |\n"
        f"| community_guide | دليل غير متاح | {SITE} | UNKNOWN | UNAVAILABLE |\n",
        encoding="utf-8",
    )
    (tmp_path / "config" / "00_system_prompt.md").write_text("TEST JENIN PROMPT", encoding="utf-8")
    (tmp_path / "config" / "00_README.md").write_text("# Config exclusion marker", encoding="utf-8")
    return tmp_path


def add_document(root, name, heading, content):
    file = root / "documents" / name
    file.write_text(f"# وثيقة {name}\n## {heading}\n{content}\n", encoding="utf-8")
    return file


def sync(sessions, corpus, provider):
    with sessions.begin() as session:
        actor = session.scalar(select(StaffUser).where(StaffUser.municipality_id == "jenin"))
        return synchronize_corpus(session, corpus, provider, actor)


def activate(client, sessions, name):
    with sessions() as session:
        association = session.scalar(select(CorpusDocument).where(CorpusDocument.path == name))
        path = f"/staff/knowledge/{association.document_id}"
    page = client.get(path)
    result = client.post(
        path + "/actions", data={"csrf_token": csrf(page), "version_number": 1, "active_number": 0,
                                 "action": "activate", "confirmed": "true"}, follow_redirects=False,
    )
    assert result.status_code == 303, result.text


def test_token_budget_and_faq_pairs():
    provider = FixtureE5()
    pair = "س: ماذا يحدث؟\nج: " + "تفاصيل " * 200
    section = Section(("عنوان", "أسئلة"), "\n".join([pair] * 3))
    passages = passage_chunks(section, provider)
    assert len(passages) == 3 and all(passage.startswith("س:") and "ج:" in passage for passage in passages)
    plain = Section(("عنوان",), " ".join(f"كلمة{index}" for index in range(950)))
    passages = passage_chunks(plain, provider)
    assert len(passages) == 3 and all(provider.length("passage", item) <= E5_LIMIT for item in passages)
    assert passages[0].split()[-60:] == passages[1].split()[:60]


def test_sync_reuses_stable_chunks_applies_edit_and_scopes_removal(sessions, corpus):
    seed_staff(sessions, role="admin", municipality="jenin")
    source = add_document(corpus, "01_synced.md", "انقطاع المياه", QUESTIONS[0][1])
    obsolete = add_document(corpus, "02_obsolete.md", "حاوية", "حاوية قديمة في هذا الموقع التجريبي.")
    (corpus / "documents" / "00_skipped.md").write_text("# Should not index", encoding="utf-8")
    with source.open("a", encoding="utf-8") as out:
        out.write("\n## مطلوب من البلدية\nINTERNAL REVIEW MARKER\n")
    provider = FixtureE5()
    initial = sync(sessions, corpus, provider)
    assert (initial.documents, initial.indexed, initial.chunks, initial.embeddings_computed) == (2, 2, 2, 2)
    assert sync(sessions, corpus, provider).unchanged == 2
    assert len(provider.calls) == 2
    with sessions.begin() as session:
        first = session.scalar(select(CorpusChunk).where(CorpusChunk.topic == "synced"))
        stable_id = first.stable_id
        document = session.scalar(select(CorpusDocument).where(CorpusDocument.path == source.name))
        document_id = document.document_id
        session.add(Municipality(id="other", name="Other test municipality"))
        session.flush()
    with source.open("a", encoding="utf-8") as out:
        out.write("\n## فقرة جديدة\nمعلومات نموذجية عن طلب جديد.\n")
    obsolete.unlink()
    result = sync(sessions, corpus, provider)
    assert (result.indexed, result.retired, result.embeddings_reused, result.embeddings_computed) == (1, 1, 1, 1)
    with sessions() as session:
        versions = session.scalars(select(KnowledgeVersion).where(
            KnowledgeVersion.document_id == document_id,
        ).order_by(KnowledgeVersion.number)).all()
        assert [version.status for version in versions] == ["retired", "ready"]
        assert all(version.embedding_model == E5_VERSION for version in versions)
        assert session.get(Municipality, "other") is not None
        bodies = list(session.scalars(select(KnowledgeChunk.content)))
        assert all("INTERNAL REVIEW MARKER" not in body for body in bodies)
        assert len(session.scalars(select(CorpusChunk).where(CorpusChunk.stable_id == stable_id)).all()) == 2


def test_scope_filters_before_ranking_and_arabic_results(client, sessions, corpus):
    seed_staff(sessions, role="admin", municipality="jenin")
    sign_in(client)
    provider = FixtureE5()
    for slot, (heading, content) in enumerate(QUESTIONS, 1):
        file = add_document(corpus, f"0{slot}_public.md", heading, content)
        write_reviews(corpus, file)
    file = add_document(corpus, "06_stale.md", "انقطاع المياه", "انقطاع المياه سجل منتهي الصلاحية.")
    write_reviews(corpus, file, end="2001-01-30")
    file = add_document(corpus, "07_internal.md", "انقطاع المياه", "انقطاع المياه خاص بالموظفين.")
    write_reviews(corpus, file, audience="staff")
    sync(sessions, corpus, provider)
    with sessions() as session:
        assert not rank_sources(session, "jenin", TODAY, QUESTIONS[0][0], query_vector(provider, QUESTIONS[0][0]))
    for slot in (1, 2, 3, 4, 6, 7):
        name = f"0{slot}_{'public' if slot < 5 else 'stale' if slot == 6 else 'internal'}.md"
        activate(client, sessions, name)
    with sessions() as session:
        for heading, expected in QUESTIONS:
            ids = rank_sources(session, "jenin", TODAY, heading, query_vector(provider, heading))
            found = load_sources(session, "jenin", TODAY, ids)
            assert found and found[0].text == expected
            assert all("خاص بالموظفين" not in row.text and "منتهي الصلاحية" not in row.text for row in found)
            assert not load_sources(session, "other", TODAY, ids)
        unknown = "متطلبات تراخيص الطائرات القمرية"
        assert not rank_sources(session, "jenin", TODAY, unknown, query_vector(provider, unknown))
    with sessions.begin() as session:
        session.get_one(CorpusSource, ("jenin", "jenin", "official")).status = "UNAVAILABLE"
    with sessions() as session:
        assert not rank_sources(session, "jenin", TODAY, QUESTIONS[0][0], query_vector(provider, QUESTIONS[0][0]))


def test_staff_search_opens_reviewed_jenin_sources_and_enforces_scope(client, sessions, corpus):
    seed_staff(sessions, role="admin", municipality="jenin")
    sign_in(client)
    public = add_document(corpus, "01_desk.md", "مواعيد المكتب", "يفتح مكتب البلدية في الصباح للزوار.")
    private = add_document(corpus, "02_staff.md", "مواعيد المكتب الداخلية", "مواعيد المكتب الداخلية خاصة بالفريق.")
    write_reviews(corpus, public)
    write_reviews(corpus, private, audience="staff")
    sync(sessions, corpus, FixtureE5())
    with sessions.begin() as session:
        departments = [
            Department(municipality_id="jenin", code=code, name=label)
            for code, label in (("roads", "Roads"), ("water", "Water"))
        ]
        session.add_all(departments)
        session.flush()
        roads, water = [item.id for item in departments]
        staff_id = session.scalar(select(StaffUser.id))
        private_document = session.scalar(select(CorpusDocument).where(CorpusDocument.path == private.name))
        version = session.scalar(select(KnowledgeVersion).where(KnowledgeVersion.document_id == private_document.document_id))
        version.department_id = water
    activate(client, sessions, public.name)
    activate(client, sessions, private.name)
    with sessions() as session:
        ids = dict(session.execute(
            select(KnowledgeVersion.file_name, KnowledgeChunk.id)
            .join(KnowledgeChunk, KnowledgeChunk.version_id == KnowledgeVersion.id)
        ).all())
    search = "/staff/knowledge/search"
    public_url = f"/staff/knowledge/sources/{ids[public.name]}"
    private_url = f"/staff/knowledge/sources/{ids[private.name]}"

    def search_for(question):
        return client.post(search, data={"question": question, "csrf_token": csrf(client.get(search))})

    page = search_for("يفتح مكتب البلدية في الصباح")
    assert page.status_code == 200 and "Verified excerpt" in page.text and public_url in page.text
    assert "Search scope <strong>Other municipality</strong>" in page.text
    assert "Telegram Q&amp;A uses the public sources only" in page.text
    approved = client.get(public_url)
    assert SITE in approved.text and "Open official source" in approved.text
    assert client.get(private_url).status_code == 200
    client.app.state.staff_agent_jobs_enabled = True
    queued = search_for("يفتح مكتب البلدية في الصباح")
    assert queued.status_code == 200 and "Queued" in queued.text
    sender = FakeTelegram()
    with httpx.Client() as http:
        worker = JeninAnswers("jenin", FixtureE5(), GroqClient("", http), corpus / "config" / "00_system_prompt.md")
        assert deliver_next(sessions, sender, jenin_answers=worker, staff_agent_jobs_enabled=True)
    with sessions() as session:
        job = session.get_one(TelegramJob, int(queued.url.path.rsplit("/", 1)[1]))
        assert job.payload["result"]["vector_lookup"] == "used" and job.payload["model"] == E5_VERSION
    assert not sender.deliveries and "Verified excerpt" in client.get(queued.url.path).text
    client.app.state.staff_agent_jobs_enabled = False
    with sessions.begin() as session:
        staff = session.get_one(StaffUser, staff_id)
        staff.role, staff.department_id = "head", roads
    assert public_url in search_for("المكتب").text
    assert private_url not in search_for("المكتب الداخلية").text
    assert client.get(private_url).status_code == 404
    with sessions.begin() as session:
        session.get_one(StaffUser, staff_id).department_id = water
    assert private_url in search_for("المكتب الداخلية").text
    assert client.get(private_url).status_code == 200
    with sessions.begin() as session:
        staff = session.get_one(StaffUser, staff_id)
        staff.role, staff.municipality_id, staff.department_id = "admin", "demo", None
    assert client.get(public_url).status_code == 404
    other_scope = search_for("المكتب").text
    assert public_url not in other_scope
    assert "Telegram Q&amp;A uses the public Knowledge Base for Other municipality" in other_scope


# Reproduce the live heading-only citation bug and ensure legacy queued selections are re-evaluated.
def test_telegram_faq_cites_answer_body_instead_of_question_heading(client, chat, sessions, corpus):
    seed_staff(sessions, role="admin", municipality="jenin")
    sign_in(client)
    questions = {
        "كيف بعرف وين وصل بلاغي؟": "أرسل /start ثم اختر «بلاغاتي» من القائمة الرئيسية.",
        "شو أعمل إذا رابط فتح الموقع انتهت صلاحيته؟": "اختر «فتح الموقع» للحصول على رابط جديد صالح مرة واحدة.",
    }
    heading_only = "كيف أطلب خدمة غير موثقة؟"
    document = "\n\n".join(f"## {question}\n\nس: {question}\nج: {answer}"
                           for question, answer in questions.items())
    document += f"\n\n## {heading_only}\n\nس: {heading_only}"
    public = upload(client, title="متابعة البلاغات", file=("faq.md", document.encode(), "text/markdown"))
    embeddings = FixtureKnowledgeEmbeddings()
    finish_indexing(sessions, embeddings)
    assert change(client, public, "activate", confirmed=True).status_code == 303
    calls = []

    def groq(request):
        body = json.loads(json.loads(request.content)["messages"][1]["content"])
        question = body["question"]
        calls.append(question)
        pairs = [(source, i, excerpt) for source in body["sources"]
                 for i, excerpt in enumerate(source["excerpts"])]
        assert all(not excerpt.startswith("##") and "ج:" in excerpt for _, _, excerpt in pairs)
        wanted = questions.get(question)
        if wanted:
            source, index, _ = next((source, i, excerpt) for source, i, excerpt in pairs if wanted in excerpt)
            assert index == 0  # The originally selected heading occupied this index.
            selection = {"status": "answered", "citations": [{"chunk_id": source["chunk_id"], "excerpt": index}]}
        else:
            assert all(heading_only not in excerpt for _, _, excerpt in pairs)
            selection = {"status": "abstained", "citations": []}
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"content": json.dumps(selection)},
        }]})

    class FailedDelivery(FakeTelegram):
        def send_message(self, payload):
            assert next(iter(questions.values())) in payload["text"]
            raise TelegramError("Fixture send failed")

    sender = FakeTelegram()
    links = WebsiteLinks("https://balagh.example.test", b"fixture-key", timedelta(minutes=5))
    with httpx.Client(transport=httpx.MockTransport(groq)) as http:
        worker = JeninAnswers("jenin", FixtureE5(), GroqClient("fixture-token", http),
                              corpus / "config" / "00_system_prompt.md")

        def deliver(receiver=sender):
            assert deliver_next(sessions, receiver, jenin_answers=worker, knowledge_embeddings=embeddings,
                                website_links=links)

        first = next(iter(questions))
        assert chat.post(chat.message(text=f"/ask {first}")).status_code == 200
        deliver(FailedDelivery())
        with sessions.begin() as session:
            job = session.scalars(select(TelegramJob).where(TelegramJob.payload["knowledge_question"].astext == first)).one()
            saved = dict(job.payload[ANSWER_FIELD])
            assert saved.pop("excerpt_version") == EXCERPT_VERSION
            job.payload = {**job.payload, ANSWER_FIELD: saved}
            job.run_at = datetime.now(UTC) - timedelta(seconds=1)
        deliver()
        assert calls == [first, first]  # Legacy paragraph positions must be reselected.
        for question, answer in questions.items():
            if question != first:
                assert chat.post(chat.message(text=f"/ask {question}")).status_code == 200
                deliver()
            message = sender.deliveries[-1]["text"]
            assert f"<blockquote>{answer}</blockquote>" in message
            assert "<blockquote>##" not in message and "<blockquote>س:" not in message
            assert 'href="https://balagh.example.test/knowledge/sources/' in message
            assert "متابعة البلاغات · v1" in message
        assert chat.post(chat.message(text=f"/ask {heading_only}")).status_code == 200
        deliver()
        assert sender.deliveries[-1]["text"] == NO_PUBLIC_SOURCE


def test_telegram_answers_from_approved_uploads_and_scoped_corpus(client, chat, sessions, corpus, settings):
    seed_staff(sessions, role="admin", municipality="jenin")
    sign_in(client)
    assert "Active, approved public documents here are available" in client.get("/staff/knowledge").text
    public = upload(client, title="Cedar service hours & access", file=txt("The Cedar office opens at nine."))
    private = upload(client, title="Internal fixture", access="internal", file=txt("The Orchid desk has a purple pass."))
    draft = upload(client, title="Inactive fixture", file=txt("The Amber counter uses a silver stamp."))
    provider = FixtureKnowledgeEmbeddings()
    finish_indexing(sessions, provider)
    assert change(client, public, "activate", confirmed=True).status_code == 303
    assert change(client, private, "activate").status_code == 303

    with sessions.begin() as session:
        staff = session.scalars(select(StaffUser)).one()
        staff_id = staff.id
        staff.municipality_id = "demo"
    assert "Telegram municipal Q&amp;A uses" in client.get("/staff/knowledge").text
    foreign = upload(client, title="Other municipality fixture", file=txt("The Birch office serves green permits."))
    finish_indexing(sessions, provider)
    assert change(client, foreign, "activate", confirmed=True).status_code == 303
    with sessions.begin() as session:
        session.get_one(StaffUser, staff_id).municipality_id = "jenin"

    reviewed = add_document(corpus, "01_public.md", *QUESTIONS[0])
    write_reviews(corpus, reviewed)
    e5 = FixtureE5()
    sync(sessions, corpus, e5)
    activate(client, sessions, reviewed.name)

    calls = []

    def groq(request):
        question = json.loads(json.loads(request.content)["messages"][1]["content"])
        calls.append(question["question"])
        snippets = [(source, i, excerpt) for source in question["sources"]
                    for i, excerpt in enumerate(source["excerpts"])]
        assert all(not any(secret in excerpt for secret in ("Orchid", "Amber", "Birch"))
                   for _, _, excerpt in snippets)
        wanted = {"When does the Cedar office open?": "The Cedar office opens at nine.",
                  "Cedar office new hours": "The Cedar office opens at eleven.",
                  QUESTIONS[0][0]: QUESTIONS[0][1]}.get(question["question"])
        match = next(((source, i) for source, i, excerpt in snippets if excerpt == wanted), None)
        if wanted is not None:
            assert match, "Expected evidence was omitted from the model's scoped context"
        if match:
            source, i = match
            selection = {"status": "answered", "citations": [{"chunk_id": source["chunk_id"], "excerpt": i}]}
            assert source["source_kind"] == ("reviewed_corpus" if wanted == QUESTIONS[0][1] else "admin_upload")
        else:
            selection = {"status": "abstained", "citations": []}
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"content": json.dumps(selection)},
        }]})

    links = WebsiteLinks("https://balagh.example.test", b"fixture-key", timedelta(minutes=5))
    sender = FakeTelegram()

    def run(question, receiver=sender):
        assert chat.post(chat.message(text=f"/ask {question}")).status_code == 200
        assert deliver_next(sessions, receiver, jenin_answers=worker, knowledge_embeddings=provider, website_links=links)

    with httpx.Client(transport=httpx.MockTransport(groq)) as http:
        worker = JeninAnswers("jenin", e5, GroqClient("fixture-token", http), corpus / "config" / "00_system_prompt.md")
        run("When does the Cedar office open?")
        delivery = sender.deliveries[-1]
        assert delivery["parse_mode"] == "HTML"
        message = delivery["text"]
        with sessions() as session:
            chunk_ids = dict(session.execute(select(KnowledgeVersion.document_id, KnowledgeChunk.id).join(
                KnowledgeChunk, KnowledgeChunk.version_id == KnowledgeVersion.id,
            ).where(KnowledgeVersion.status.in_(("active", "ready")))).all())
        public_chunk = chunk_ids[int(public.rsplit("/", 1)[1])]
        assert "The Cedar office opens at nine." in message and "Cedar service hours &amp; access · v1" in message
        assert "<blockquote>" in message
        assert f'<a href="{links.origin}/knowledge/sources/{public_chunk}">' in message
        assert client.get(f"/knowledge/sources/{public_chunk}").status_code == 200
        for forbidden in (private, draft, foreign):
            assert client.get(f"/knowledge/sources/{chunk_ids[int(forbidden.rsplit('/', 1)[1])]}").status_code == 404

        for question in ("Orchid desk purple pass", "Amber counter silver stamp", "Birch green permits", "Lunar cactus gardening"):
            run(question)
            assert sender.deliveries[-1]["text"] == NO_PUBLIC_SOURCE
        run(QUESTIONS[0][0])
        assert QUESTIONS[0][1] in sender.deliveries[-1]["text"] and SITE in sender.deliveries[-1]["text"]

        assert client.post(f"{public}/versions", data={
            "csrf_token": csrf(client.get(public)), "access_scope": "public", "department_id": 0,
        }, files={"file": txt("The Cedar office opens at eleven.")}, follow_redirects=False).status_code == 303
        finish_indexing(sessions, provider)
        assert change(client, public, "activate", active=1, version=2, confirmed=True).status_code == 303
        assert client.get(f"/knowledge/sources/{public_chunk}").status_code == 404

        class FailedDelivery(FakeTelegram):
            def send_message(self, payload):
                assert "The Cedar office opens at eleven." in payload["text"] and "v2" in payload["text"]
                raise TelegramError("Fixture send failed")

        run("Cedar office new hours", FailedDelivery())
        with sessions.begin() as session:
            job = session.scalar(select(TelegramJob).where(TelegramJob.state == "pending"))
            assert job.payload[LOOKUP_FIELD]["upload_vector_lookup"] == "used"
            assert job.payload[ANSWER_FIELD]["selection"]["status"] == "answered"
            job.run_at = datetime.now(UTC) - timedelta(seconds=1)
        assert change(client, public, "deactivate", active=2, version=2).status_code == 303
        prior_calls = len(calls)
        assert deliver_next(sessions, sender, jenin_answers=worker, knowledge_embeddings=provider, website_links=links)
        assert sender.deliveries[-1]["text"] == NO_PUBLIC_SOURCE and len(calls) == prior_calls


def test_configured_corpus_sync_resumes_and_preserves_the_active_version(
    client, sessions, corpus, settings, monkeypatch,
):
    seed_staff(sessions, role="admin", municipality="jenin")
    sign_in(client)
    approved = add_document(corpus, "01_approved.md", *QUESTIONS[0])
    write_reviews(corpus, approved)
    sync(sessions, corpus, FixtureE5())
    activate(client, sessions, approved.name)
    draft = add_document(corpus, "02_new.md", *QUESTIONS[1])
    write_reviews(corpus, draft)

    class IntermittentE5(FixtureE5):
        attempts = 0

        def encode(self, kind, texts):
            self.attempts += 1
            if self.attempts == 1:
                raise EmbeddingUnavailable("Fixture outage")
            return super().encode(kind, texts)

    provider = IntermittentE5()
    monkeypatch.setattr("balagh.worker.E5Worker", lambda *args, **kwargs: provider)
    enabled = settings.model_copy(update={
        "staff_agent_jobs_enabled": True,
        "jenin_sync_admin_username": "reviewer",
        "jenin_corpus_root": corpus,
    })
    client.app.state.staff_agent_jobs_enabled = True
    sender = FakeTelegram()
    with httpx.Client() as http:
        groq = GroqClient("", http)
        worker = configure_jenin(enabled, sessions, groq)
        configure_jenin(enabled, sessions, groq)
        with sessions() as session:
            job = session.scalars(select(TelegramJob).where(TelegramJob.kind == JENIN_SYNC)).one()
            assert job.state == "pending" and job.payload["model"] == E5_VERSION
            job_id = job.id
        assert deliver_next(
            sessions, sender, jenin_answers=worker, jenin_sync_root=corpus, staff_agent_jobs_enabled=True,
        )
        with sessions.begin() as session:
            job = session.get_one(TelegramJob, job_id)
            assert job.state == "pending" and "could not index" in job.last_error
            assert session.scalars(select(KnowledgeVersion.status)).all() == ["active"]
            job.run_at = datetime.now(UTC) - timedelta(seconds=1)
        with sessions.begin() as session:
            claim = claim_next(session, datetime.now(UTC), (JENIN_SYNC,))
            assert claim.job_id == job_id
        run_jenin_sync(sessions, claim, corpus, "jenin", provider)
        with sessions.begin() as session:
            job = session.get_one(TelegramJob, job_id)
            assert job.payload["result"]["indexed"] == 1 and job.state == "sending"
            job.lease_until = datetime.now(UTC) - timedelta(seconds=1)
        assert deliver_next(
            sessions, sender, jenin_answers=worker, jenin_sync_root=corpus, staff_agent_jobs_enabled=True,
        )
    with sessions() as session:
        job = session.get_one(TelegramJob, job_id)
        assert job.state == "sent" and job.attempts == 3
        assert sorted(session.scalars(select(KnowledgeVersion.status)).all()) == ["active", "ready"]
    assert provider.attempts == 2 and not sender.deliveries
    page = client.get("/staff/knowledge")
    assert "Jenin corpus synchronization" in page.text and "1 indexed" in page.text


@pytest.mark.parametrize("retire", [False, True])
def test_queued_answer_recovers_with_source_and_provider_checkpoints(client, chat, sessions, corpus, settings, retire):
    seed_staff(sessions, role="admin", municipality="jenin")
    sign_in(client)
    provider = FixtureE5()
    file = add_document(corpus, "01_public.md", *QUESTIONS[0])
    write_reviews(corpus, file)
    sync(sessions, corpus, provider)
    activate(client, sessions, file.name)
    update = chat.message(text="/ask انقطاع المياه")
    assert chat.post(update).status_code == 200
    assert chat.post(update).status_code == 200
    model_calls = []

    def groq(request):
        body = json.loads(request.content)
        model_calls.append(body["model"])
        assert body["model"] == ANSWER_MODEL
        assert body["messages"][0]["content"].startswith("TEST JENIN PROMPT")
        data = json.loads(body["messages"][1]["content"])
        assert data["question"] == "انقطاع المياه"
        [source] = data["sources"]
        assert source["excerpts"] == [QUESTIONS[0][1]]
        assert source["source_url"] == SITE
        selection = {"status": "answered", "citations": [{"chunk_id": source["chunk_id"], "excerpt": 0}]}
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"content": json.dumps(selection)},
        }], "usage": {"prompt_tokens": 100, "completion_tokens": 20}})

    class FailedDelivery(FakeTelegram):
        def send_message(self, payload):
            assert QUESTIONS[0][1] in payload["text"]
            raise TelegramError("Fixture send failed")

    fresh_sessions = sessionmaker(sessions.kw["bind"])
    with httpx.Client(transport=httpx.MockTransport(groq)) as http:
        def restart_worker():
            return JeninAnswers(
                "jenin", provider, GroqClient("fixture-token", http, GroqUsage(fresh_sessions, settings)),
                corpus / "config" / "00_system_prompt.md",
            )

        # The API created a durable job before either worker existed.
        assert deliver_next(sessions, FailedDelivery(), jenin_answers=restart_worker())
        with sessions.begin() as session:
            job = session.scalars(select(TelegramJob).where(
                TelegramJob.payload["knowledge_question"].astext == "انقطاع المياه",
            )).one()
            assert job.state == "pending" and job.payload[LOOKUP_FIELD]["embedding_model"] == E5_VERSION
            assert job.payload[ANSWER_FIELD]["model"] == ANSWER_MODEL
            job.run_at = datetime.now(UTC) - timedelta(seconds=1)
            if retire:
                session.get_one(CorpusSource, ("jenin", "jenin", "official")).status = "UNAVAILABLE"
        sender = FakeTelegram()
        assert deliver_next(fresh_sessions, sender, jenin_answers=restart_worker())
        assert not deliver_next(fresh_sessions, sender, jenin_answers=restart_worker())
        assert model_calls == [ANSWER_MODEL]
        assert [kind for kind, _ in provider.calls].count("query") == 1
        [answer] = sender.deliveries
        assert (answer["text"] == NO_PUBLIC_SOURCE) == retire
        if not retire:
            assert QUESTIONS[0][1] in answer["text"] and SITE in answer["text"]
        assert chat.post(chat.message(text="/ask ما حالة بلاغي؟")).status_code == 200
        assert deliver_next(fresh_sessions, sender, jenin_answers=restart_worker())
        assert "بلاغاتي" in sender.deliveries[-1]["text"] and model_calls == [ANSWER_MODEL]
    with sessions() as session:
        request = session.scalars(select(ProviderRequest)).one()
        assert (request.operation, request.municipality_id, request.outcome) == ("knowledge", "jenin", "responded")
