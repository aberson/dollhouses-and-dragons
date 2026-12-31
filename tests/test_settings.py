"""Parent settings contract, persistence and validation at the HTTP boundary."""

import pytest

from helpers import local_client, make_app, open_session


def test_settings_defaults_choices_and_persistence(client, settings, authorize):
    body = client.get("/api/settings").json()
    assert body["picture_style_default"] == (
        "a bright, gentle, friendly children's storybook illustration for young children"
    )
    assert body["picture_rules"] == [
        {
            "key": "picture_rule_gentle",
            "sentence": "Nothing scary, violent, gloomy or sad.",
        },
        {
            "key": "picture_rule_kind_creatures",
            "sentence": "Any creature looks silly and kind.",
        },
        {
            "key": "picture_rule_no_words",
            "sentence": "No words, letters or numbers anywhere in the picture.",
        },
    ]
    assert body["picture_style_max"] == 400
    assert body["limits"] == {
        "suggest_interval_s": {"min": 30, "max": 600, "default": 60},
        "drip_interval_s": {"min": 5, "max": 120, "default": 15},
        "suggestions_per_call": {"min": 1, "max": 6, "default": 4},
        "picture_interval_s": {"min": 30, "max": 900, "default": 300},
    }
    assert body["values"] == {
        "suggest_interval_s": 60,
        "drip_interval_s": 15,
        "suggestions_per_call": 4,
        "picture_interval_s": 300,
        "suggestions_paused": False,
        "pictures_paused": True,
        "picture_style": "",
        "picture_rule_gentle": True,
        "picture_rule_kind_creatures": True,
        "picture_rule_no_words": True,
        "mic_paused": False,
        "text_models": {
            "suggest": {"provider": "claude", "model": "haiku"},
            "summary": {"provider": "claude", "model": "sonnet"},
        },
    }
    assert [(m["provider"], m["model"]) for m in body["text_model_choices"]] == [
        ("claude", "haiku"),
        ("claude", "sonnet"),
        ("claude", "opus"),
        ("codex", "gpt-6-luna"),
        ("codex", "gpt-6.2-astra"),
    ]
    open_session(client)
    patch = {
        "drip_interval_s": 5,
        "text_models": {"suggest": {"provider": "codex", "model": "gpt-6-luna"}},
    }
    values = client.put("/api/settings", json=patch).json()["values"]
    assert values["text_models"] == {
        **patch["text_models"],
        "summary": {"provider": "claude", "model": "sonnet"},
    }
    with local_client(make_app(settings)) as restarted:
        authorize(restarted)
        assert restarted.get("/api/settings").json()["values"] == values


@pytest.mark.parametrize(
    ("name", "low", "high"),
    [
        ("suggest_interval_s", 30, 600),
        ("drip_interval_s", 5, 120),
        ("suggestions_per_call", 1, 6),
    ],
)
def test_both_boundaries_and_atomic_rejection(client, name, low, high):
    for value in (low, high):
        assert client.put("/api/settings", json={name: value}).json()["values"][name] == value
    for value in (low - 1, high + 1):
        response = client.put("/api/settings", json={name: value, "suggestions_paused": True})
        assert (response.status_code, response.json()["error"]["code"]) == (422, "out_of_range")
        values = client.get("/api/settings").json()["values"]
        assert values[name] == high
        assert values["suggestions_paused"] is False


@pytest.mark.parametrize(
    ("task", "provider", "model"),
    [
        ("unknown", "claude", "haiku"),
        ("suggest", "codex", "haiku"),
        ("summary", "claude", "unlisted"),
    ],
)
def test_invalid_model_pair(client, task, provider, model):
    response = client.put(
        "/api/settings", json={"text_models": {task: {"provider": provider, "model": model}}}
    )
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_model")
