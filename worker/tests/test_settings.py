from starlette.testclient import TestClient

from kura_worker.server import create_app


def client(store, host="127.0.0.1"):
    return TestClient(
        create_app(store), base_url="http://127.0.0.1:8765", client=(host, 5000)
    )


def test_video_transcription_starts_on_and_can_be_switched(store):
    api = client(store)

    assert api.get("/api/settings").json() == {"transcribe_videos": True}

    response = api.put("/api/settings", json={"transcribe_videos": False})

    assert response.status_code == 200
    assert response.json() == {"transcribe_videos": False}
    assert store.transcribe_videos() is False
    assert api.get("/api/settings").json() == {"transcribe_videos": False}


def test_bad_settings_are_refused(store):
    api = client(store)

    assert api.put("/api/settings", json={"transcribe_videos": "no"}).status_code == 400
    assert api.put("/api/settings", json={}).status_code == 400
    assert store.transcribe_videos() is True


def test_other_devices_cannot_change_settings(store):
    remote = client(store, "192.168.1.35")

    assert remote.put(
        "/api/settings", json={"transcribe_videos": False}
    ).status_code in (401, 403)
    assert store.transcribe_videos() is True
