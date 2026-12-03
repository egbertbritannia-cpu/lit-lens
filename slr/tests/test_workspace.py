from fastapi.testclient import TestClient

from app.main import create_app


def test_active_project_persists_in_database_and_clears_on_delete(client, test_settings):
    assert client.get("/api/v1/workspace/active-project").json() == {"project_id": None}
    project = client.post("/api/v1/projects", json={"name": "Persistent selection"}).json()
    pid = project["id"]
    before = client.get(f"/api/v1/projects/{pid}/dashboard").json()["last_activity_at"]
    assert client.put("/api/v1/workspace/active-project", json={"project_id": pid}).json() == {"project_id": pid}
    assert client.get(f"/api/v1/projects/{pid}/dashboard").json()["last_activity_at"] == before
    with TestClient(create_app(test_settings)) as reopened:
        assert reopened.get("/api/v1/workspace/active-project").json() == {"project_id": pid}
        assert reopened.put("/api/v1/workspace/active-project", json={"project_id": 999999}).status_code == 404
        assert reopened.get("/api/v1/workspace/active-project").json() == {"project_id": pid}
    assert client.delete(f"/api/v1/projects/{pid}").status_code == 204
    assert client.get("/api/v1/workspace/active-project").json() == {"project_id": None}
