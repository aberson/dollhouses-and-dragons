"""End runs in order, survives interruptions, and carries only approved game data forward."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from dnd.ai import summarizer
from dnd.ai.prompts import suggestion_prompt, summary_prompt
from dnd.config import MAX_STORY_CHARS
from dnd.game import engine as engine_module
from dnd.storage.images import write_picture
from helpers import (
    VALID_OPTIONS,
    append_event,
    local_client,
    make_app,
    open_session,
    pair_child,
    read_events,
)


def character(client, sid, seat, name):
    client.post(
        f"/api/sessions/{sid}/players/{seat}/character", json={"character_name": name}
    ).raise_for_status()


def picture(client, cid, sid, purpose, data, *, approved):
    paths = client.app.state.engine.paths
    image = write_picture(paths.images_dir(cid, sid), data)
    job = "job-" + image[4:16]
    append_event(
        client, cid, sid, "image_requested", {"job_id": job, "purpose": purpose, "seat": "p1"}
    )
    append_event(client, cid, sid, "image_ready", {"job_id": job, "image_id": image})
    if approved:
        client.post(f"/api/sessions/{sid}/images/{image}/approve").raise_for_status()
    return image


def files(folder: Path):
    return {
        p.relative_to(folder): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in folder.rglob("*")
        if p.is_file()
    }


def test_end_and_continue_campaign(client):
    app = client.app
    paths = app.state.engine.paths
    cid, sid = open_session(client, players=("Child A", "Child B"))
    base = f"/api/sessions/{sid}"
    character(client, sid, "p1", "Vimbrel")
    character(client, sid, "p2", "Yondel")
    client.post(base + "/start").raise_for_status()
    append_event(client, cid, sid, "scene_set", {"title": "Bimblefen", "detail": ""})
    avatar = picture(client, cid, sid, "avatar", b"approved portrait", approved=True)
    old_scene = picture(client, cid, sid, "scene", b"first approved scene", approved=True)
    scene = picture(client, cid, sid, "scene", b"last approved scene", approved=True)
    unused = picture(client, cid, sid, "scene", b"never approved", approved=False)
    other = paths.images_dir(cid, "session-099")
    other.mkdir(parents=True)
    assert write_picture(other, b"never approved") == unused
    note = paths.images_dir(cid, sid) / "notes.txt"
    note.write_text("keep")
    old_token = pair_child(app, client, "p1")
    child = {"X-Dnd-Token": old_token}
    assert client.post(base + "/end", headers=child).status_code == 403
    assert client.get("/api/child/view", headers=child).status_code == 200
    client.put(
        "/api/settings",
        json={"text_models": {"summary": {"provider": "codex", "model": "gpt-6-luna"}}},
    ).raise_for_status()
    ai = app.state.suggester
    ai.providers["codex"].reply = "Vimbrel woke the yondelfin."
    result = client.post(base + "/end")
    result.raise_for_status()
    assert read_events(app, cid, sid)[-1]["type"] == "session_ended"
    assert result.json() == {"version": len(read_events(app, cid, sid))}
    assert paths.summary_file(cid, sid).read_text() == "Vimbrel woke the yondelfin."
    [(prompt, model)] = ai.providers["codex"].calls
    assert model == "gpt-6-luna" and "Bimblefen" in prompt
    for image in (avatar, old_scene, scene):
        assert paths.image_file(cid, sid, image).is_file()
    assert not paths.image_file(cid, sid, unused).exists()
    assert note.read_text() == "keep"
    assert (other / unused).read_bytes() == b"never approved"
    assert paths.character_avatar(cid, "vimbrel").read_bytes() == b"approved portrait"
    assert client.get("/api/child/view", headers=child).status_code == 401
    assert client.get(f"/api/files/{cid}/{sid}/{avatar}", headers=child).status_code == 401
    before = files(paths.campaign_dir(cid))
    assert client.post(base + "/end").json() == result.json()
    assert files(paths.campaign_dir(cid)) == before
    assert len(ai.providers["codex"].calls) == 1
    # This unrelated directory exists only to detect over-broad picture cleanup.
    (other / unused).unlink()
    other.rmdir()
    other.parent.rmdir()
    created = client.post(
        f"/api/campaigns/{cid}/sessions", json={"name": "Return", "options": VALID_OPTIONS}
    )
    assert created.json() == {"id": "session-002"}
    lobby = client.get("/api/sessions/current").json()
    assert lobby["story_so_far"] == "Vimbrel woke the yondelfin."
    assert lobby["saved_characters"] == [
        {
            "character_id": "vimbrel",
            "name": "Vimbrel",
            "avatar_url": f"/api/files/{cid}/characters/vimbrel",
        },
        {"character_id": "yondel", "name": "Yondel", "avatar_url": None},
    ]
    client.post(
        "/api/sessions/session-002/players", json={"label": "Child A", "character_name": "Vimbrel"}
    ).raise_for_status()
    token = pair_child(app, client, "p1")
    own = {"X-Dnd-Token": token}
    view = client.get("/api/child/view", headers=own).json()
    copied = f"/api/files/{cid}/session-002/{avatar}"
    assert view["me"]["avatar_url"] == copied
    assert client.get(copied, headers=own).content == b"approved portrait"
    assert client.get(f"/api/files/{cid}/{sid}/{avatar}", headers=own).status_code == 403
    assert "yondelfin" not in str(view)
    client.post("/api/sessions/session-002/players", json={"label": "Child B"}).raise_for_status()
    sibling = {"X-Dnd-Token": pair_child(app, client, "p2")}
    assert client.get("/api/child/view", headers=sibling).json()["me"]["avatar_url"] is None
    assert client.get(copied, headers=sibling).status_code == 403
    assert client.get("/api/child/view", headers=child).status_code == 401
    client.post("/api/sessions/session-002/start").raise_for_status()
    client.portal.call(ai.tick)
    client.post("/api/sessions/session-002/suggest-now").raise_for_status()

    async def finish_batch():
        await ai.tick()
        if ai.job:
            await ai.job

    client.portal.call(finish_batch)
    assert "Vimbrel woke the yondelfin." in ai.providers["claude"].calls[-1][0]
    client.post("/api/sessions/session-002/end").raise_for_status()
    state = app.state.engine.peek_state(cid, "session-002")
    assert avatar in state.approved_images
    assert paths.image_file(cid, "session-002", avatar).read_bytes() == b"approved portrait"
    assert paths.character_avatar(cid, "vimbrel").read_bytes() == b"approved portrait"


@pytest.mark.parametrize(
    "boundary",
    ["session_summary", "save_story", "save_characters", "remove_unapproved", "revoke", "append"],
)
def test_interrupted_end_retries_in_order(client, monkeypatch, boundary):
    app = client.app
    engine = app.state.engine
    cid, sid = open_session(client, players=("Child A",))
    character(client, sid, "p1", "Frembel")
    token = pair_child(app, client, "p1")
    path = f"/api/sessions/{sid}/end"
    steps = []
    failing = True

    def observe(owner, name, step):
        original = getattr(owner, name)

        def wrapper(*args):
            nonlocal failing
            steps.append(step)
            if failing and step == boundary:
                failing = False
                raise OSError("interrupted before " + step)
            return original(*args)

        monkeypatch.setattr(owner, name, wrapper)

    for step in ("session_summary", "save_story", "save_characters", "remove_unapproved"):
        observe(summarizer, step, step)
    observe(engine, "revoke_session_tokens", "revoke")
    observe(engine_module, "append_event", "append")
    with pytest.raises(OSError, match="interrupted before"):
        client.post(path)
    order = [
        "save_characters",
        "remove_unapproved",
        "revoke",
        "append",
        "session_summary",
        "save_story",
    ]
    ended = boundary in {"session_summary", "save_story"}
    assert steps == order[: order.index(boundary) + 1]
    assert any(e["type"] == "session_ended" for e in read_events(app, cid, sid)) == ended
    assert client.get("/api/child/view", headers={"X-Dnd-Token": token}).status_code == (
        401 if ended or boundary == "append" else 200
    )
    steps.clear()
    engine.forget(cid, sid)
    client.post(path).raise_for_status()
    assert steps == (order[-2:] if ended else order)
    assert client.get("/api/child/view", headers={"X-Dnd-Token": token}).status_code == 401
    assert [e["type"] for e in read_events(app, cid, sid)].count("session_ended") == 1
    assert len(app.state.suggester.providers["claude"].calls) == 1


def test_startup_skips_unreadable_history(client, settings, authorize):
    cid, sid = open_session(client)
    client.post(f"/api/sessions/{sid}/end").raise_for_status()
    paths = client.app.state.engine.paths
    paths.campaign_dir("unfinished").mkdir()
    events = paths.events_file(cid, sid)
    events.write_bytes(b"damaged line\n" + events.read_bytes())
    with local_client(make_app(settings)) as restarted:
        authorize(restarted)
        assert restarted.get(f"/api/campaigns/{cid}").json()["summary_pending"] is None


def test_repeat_end_repairs_mismatched_checkpoint(client):
    cid, sid = open_session(client)
    base = f"/api/sessions/{sid}/end"
    client.post(base).raise_for_status()
    path = client.app.state.engine.paths.summary_file(cid, sid)
    checkpoint = path.with_suffix(".checkpoint.json")
    checkpoint.write_text(json.dumps({"seq": 0, "previous": ""}), encoding="utf-8")
    assert client.get(f"/api/campaigns/{cid}").json()["summary_pending"] == "session-001"
    client.app.state.suggester.providers["claude"].reply = "Recovered."
    client.post(base).raise_for_status()
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert detail["summary_pending"] is None
    assert detail["story_so_far"] == "Recovered."


def test_summary_fallback_contains_events_and_prior_story(client, monkeypatch):
    cid, sid = open_session(client)
    summarizer.save_story(client.app.state.engine.paths, cid, "Earlier at Yemlin.")
    append_event(client, cid, sid, "scene_set", {"title": "Ulvora", "detail": ""})

    append_event(client, cid, sid, "steer_note", {"text": "Discard the Unimble plan"})
    models = []

    def fail(prompt, model, cancel):
        models.append(model)
        raise RuntimeError("fake unavailable")

    notices = []
    hub = client.app.state.pubsub
    publish = hub.publish_threadsafe

    def record(envelope, **kwargs):
        if envelope.topic == "notices":
            notices.append(envelope.payload)
        return publish(envelope, **kwargs)

    monkeypatch.setattr(hub, "publish_threadsafe", record)
    monkeypatch.setattr(client.app.state.suggester.providers["claude"], "generate", fail)
    client.post(f"/api/sessions/{sid}/end").raise_for_status()
    saved = client.get(f"/api/campaigns/{cid}").json()["story_so_far"]
    assert notices == [
        {"level": "warn", "source": "text", "message": "Saved a short event recap instead."}
    ]
    assert "Unimble" not in saved
    assert models == ["sonnet"]
    assert "Earlier at Yemlin." in saved and "scene_set" in saved and "Ulvora" in saved


@pytest.mark.parametrize("restart", [False, True])
def test_ending_releases_children_before_story(client, settings, authorize, monkeypatch, restart):
    app = client.app
    cid, sid = open_session(client, players=("Child A",))
    character(client, sid, "p1", "Zinvrel")
    avatar = picture(client, cid, sid, "avatar", b"approved portrait", approved=True)
    pending = picture(client, cid, sid, "scene", b"unapproved", approved=False)
    child = {"X-Dnd-Token": pair_child(app, client, "p1")}
    paths = app.state.engine.paths
    entered, release = threading.Event(), threading.Event()

    def slow(*args):
        entered.set()
        assert release.wait(15)
        return "First story."

    provider = app.state.suggester.providers["claude"]
    with ThreadPoolExecutor(2) as pool, monkeypatch.context() as patch:
        patch.setattr(provider, "generate", slow)
        end = pool.submit(client.post, f"/api/sessions/{sid}/end")
        try:
            assert entered.wait(5)
            assert client.get("/api/child/view", headers=child).status_code == 401
            pick = client.post(
                "/api/child/pick", headers=child, json={"action_set_id": "act-1", "choice_index": 0}
            )
            assert pick.status_code == 401
            assert paths.character_avatar(cid, "zinvrel").read_bytes() == b"approved portrait"
            assert paths.image_file(cid, sid, avatar).exists()
            assert not paths.image_file(cid, sid, pending).exists()
            assert client.get(f"/api/campaigns/{cid}").json()["summary_pending"] == "session-001"
            if restart:
                with local_client(make_app(settings)) as reopened:
                    authorize(reopened)
                    restored = reopened.get(f"/api/campaigns/{cid}").json()
                    assert restored["summary_pending"] is None
                    assert restored["story_so_far"] == '{"suggestions":[]}'
                    assert restored["characters"][0]["name"] == "Zinvrel"
            else:
                creating = pool.submit(
                    client.post,
                    f"/api/campaigns/{cid}/sessions",
                    json={"name": "Again", "options": VALID_OPTIONS},
                )
                with pytest.raises(TimeoutError):
                    creating.result(0.2)
        finally:
            release.set()
        end.result(5).raise_for_status()
        if not restart:
            assert creating.result(5).json() == {"id": "session-002"}
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert detail["summary_pending"] is None
    if restart:
        assert paths.summary_file(cid, sid).read_text() == detail["story_so_far"]
        assert detail["story_so_far"] == '{"suggestions":[]}'
    else:
        assert detail["story_so_far"] == "First story."
        provider.reply = "Second story."
        client.post("/api/sessions/session-002/end").raise_for_status()
        assert client.get(f"/api/campaigns/{cid}").json()["summary_pending"] is None
        summarizer.save_story(paths, cid, "Late first story.", "session-001")
        assert client.get(f"/api/campaigns/{cid}").json()["story_so_far"] == "Second story."
        client.post("/api/sessions/session-001/end").raise_for_status()
        assert client.get(f"/api/campaigns/{cid}").json()["story_so_far"] == "Second story."


def test_end_retry_names_its_campaign_when_session_numbers_repeat(client):
    first, sid = open_session(client, name="Zelmora")
    end = f"/api/sessions/{sid}/end"
    original = client.post(end).json()
    second, again = open_session(client, name="Ondrel")
    assert again == "session-001"
    assert client.post(end, params={"campaign_id": first}).json() == original
    assert client.get("/api/sessions/current").json()["campaign"]["id"] == second
    client.post(end, params={"campaign_id": second}).raise_for_status()
    assert client.post(end).status_code == 409


@pytest.mark.parametrize("missing", [False, True])
def test_saved_avatar_must_match_the_recorded_approval(client, missing):
    cid, sid = open_session(client, players=("Child A",))
    character(client, sid, "p1", "Yemlin")
    picture(client, cid, sid, "avatar", b"approved image", approved=True)
    client.post(f"/api/sessions/{sid}/end").raise_for_status()
    paths = client.app.state.engine.paths
    avatar = paths.character_avatar(cid, "yemlin")
    if missing:
        avatar.unlink()
    else:
        avatar.write_bytes(b"unapproved replacement")
    client.post(
        f"/api/campaigns/{cid}/sessions", json={"name": "Return", "options": VALID_OPTIONS}
    ).raise_for_status()
    client.post(
        "/api/sessions/session-002/players", json={"label": "Child A", "character_name": "Yemlin"}
    ).raise_for_status()
    token = pair_child(client.app, client, "p1")
    view = client.get("/api/child/view", headers={"X-Dnd-Token": token}).json()
    assert view["me"]["name"] == "Yemlin" and view["me"]["avatar_url"] is None
    assert not list(paths.images_dir(cid, "session-002").glob("*.jpg"))


def test_pairing_and_final_revocation_share_one_critical_section(client, monkeypatch):
    from dnd.api import auth

    app = client.app
    _, sid = open_session(client, players=("Child A",))
    lock = app.state.engine.pairing_lock
    observed = []

    def observe(owner, name):
        original = getattr(owner, name)

        def wrapped(*args, **kwargs):
            observed.append((name, lock.locked()))
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapped)

    observe(auth, "issue_code")
    observe(auth, "issue_token")
    observe(app.state.engine, "revoke_session_tokens")
    observe(engine_module, "append_event")
    token = pair_child(app, client, "p1")
    code = client.post("/api/auth/pairing-codes", json={"seat": "p1"}).json()["code"]
    client.post(f"/api/sessions/{sid}/end").raise_for_status()
    assert observed == [
        ("issue_code", True),
        ("issue_token", True),
        ("issue_code", True),
        ("revoke_session_tokens", True),
        ("append_event", True),
    ]
    assert client.post("/api/auth/pair", json={"code": code}).status_code == 401
    assert client.get("/api/child/view", headers={"X-Dnd-Token": token}).status_code == 401


def test_picture_finishing_after_end_cannot_restore_a_never_approved_duplicate(client, monkeypatch):
    cid, sid = open_session(client, players=("Child A",))
    base = f"/api/sessions/{sid}"
    client.post(base + "/start").raise_for_status()
    data = b"unapproved scene"
    image = picture(client, cid, sid, "scene", data, approved=False)
    queue = client.app.state.image_jobs
    paths = client.app.state.engine.paths
    release = threading.Event()
    entered = threading.Event()

    def slow_duplicate(job):
        entered.set()
        assert release.wait(10)
        return write_picture(paths.images_dir(cid, sid), data)

    monkeypatch.setattr(queue, "_work", slow_duplicate)
    client.post(base + "/images/request").raise_for_status()
    try:
        assert entered.wait(5)
        client.post(base + "/end").raise_for_status()
        assert not paths.image_file(cid, sid, image).exists()
    finally:
        release.set()
        client.portal.call(queue.wait_idle)
    assert not paths.image_file(cid, sid, image).exists()
    assert read_events(client.app, cid, sid)[-1]["type"] == "session_ended"


def test_retry_after_final_event_repairs_session_record_without_repeating_end(client, monkeypatch):
    cid, sid = open_session(client)
    audio = client.app.state.audio
    audio.key = (cid, sid)
    revocations = []
    hub = client.app.state.pubsub
    revoke = hub.revoke_session

    def record_revoke(key):
        revocations.append(key)
        return revoke(key)

    monkeypatch.setattr(hub, "revoke_session", record_revoke)
    original = engine_module.update_session_record

    def interrupt(paths, campaign, session, changes):
        if changes.get("status") == "ended":
            raise OSError("session record unavailable")
        return original(paths, campaign, session, changes)

    with monkeypatch.context() as patch:
        patch.setattr(engine_module, "update_session_record", interrupt)
        with pytest.raises(OSError, match="session record unavailable"):
            client.post(f"/api/sessions/{sid}/end")
    log = read_events(client.app, cid, sid)
    assert [event["type"] for event in log] == ["session_ended"]
    result = client.post(f"/api/sessions/{sid}/end")
    assert result.json() == {"version": 1}
    assert read_events(client.app, cid, sid) == log
    campaign = client.get(f"/api/campaigns/{cid}").json()
    assert campaign["sessions"][0]["status"] == "ended"
    assert audio.key is None
    assert revocations == [(cid, sid)]
    assert len(client.app.state.suggester.providers["claude"].calls) == 1


def test_story_and_prompt_limits(client):
    assert MAX_STORY_CHARS == 4096
    cid, sid = open_session(client)
    oversized = "V\x00i\u202ambrel " + "q" * 9000
    client.app.state.suggester.providers["claude"].reply = oversized
    client.post(f"/api/sessions/{sid}/end").raise_for_status()
    expected = "Vimbrel " + "q" * 4088
    assert client.app.state.engine.paths.summary_file(cid, sid).read_text() == expected
    assert client.get(f"/api/campaigns/{cid}").json()["story_so_far"] == expected
    prompt = summary_prompt(oversized, oversized)
    assert json.loads(prompt.splitlines()[-1]) == {"earlier_story": expected, "events": expected}
    suggestion = suggestion_prompt({"status": "playing"}, None, oversized, [], 2)
    data = suggestion.split("Game data: ")[1].splitlines()[0]
    assert json.loads(data)["story_so_far"] == expected


def test_repeated_fallback_keeps_recent_events_within_storage_and_prompt_limits(client):
    cid, sid = open_session(client)
    provider = client.app.state.suggester.providers["claude"]
    provider.reply = ""
    paths = client.app.state.engine.paths
    for number in range(3):
        if number:
            sid = client.post(
                f"/api/campaigns/{cid}/sessions", json={"name": "More", "options": VALID_OPTIONS}
            ).json()["id"]
        append_event(client, cid, sid, "scene_set", {"title": "w" * 9000})
        marker = f"Yimvrel {number}"
        append_event(client, cid, sid, "scene_set", {"title": marker})
        client.post(f"/api/sessions/{sid}/end").raise_for_status()
        memory = client.get(f"/api/campaigns/{cid}").json()["story_so_far"]
        assert memory == paths.summary_file(cid, sid).read_text()
        assert len(memory) <= 4096 and marker in memory
        context = json.loads(provider.calls[-1][0].splitlines()[-1])
        assert len(context["events"]) <= 4096 and marker in context["events"]
        assert len(context["earlier_story"]) <= 4096


def test_new_events_invalidate_interrupted_summary(client, monkeypatch):
    cid, sid = open_session(client)
    app = client.app
    provider = app.state.suggester.providers["claude"]
    provider.reply = "First draft."
    summarizer.save_story(app.state.engine.paths, cid, "Earlier story.")
    append_event(client, cid, sid, "scene_set", {"title": "Yimvin"})
    url = f"/api/sessions/{sid}/end"

    def interrupt(*args):
        raise OSError("interrupted revocation")

    with monkeypatch.context() as patch:
        patch.setattr(app.state.engine, "revoke_session_tokens", interrupt)
        with pytest.raises(OSError, match="interrupted revocation"):
            client.post(url)
    append_event(client, cid, sid, "scene_set", {"title": "At Ulvona"})
    provider.reply = "They reached Ulvona."
    client.post(url).raise_for_status()
    assert len(provider.calls) == 1
    context = json.loads(provider.calls[0][0].splitlines()[-1])
    assert context["earlier_story"] == "Earlier story."
    assert "At Ulvona" in context["events"]
    assert client.get(f"/api/campaigns/{cid}").json()["story_so_far"] == "They reached Ulvona."
