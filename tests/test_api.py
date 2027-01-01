import json, warnings
from concurrent.futures import ThreadPoolExecutor
import pytest
warnings.filterwarnings("ignore")
from fastapi.testclient import TestClient
from app.main import app
from app.plant.presets import presets

c = TestClient(app)
P = presets()


def test_health_and_docs():
    h = c.get("/healthz").json()
    assert h["status"] == "ready" and h["plant_write"] is False and c.get("/docs").status_code == 200


def test_no_actuation_endpoint():
    for path, ops in app.openapi()["paths"].items():
        assert set(ops) <= {"get", "post"}
        assert not any(w in path for w in ("write", "actuate", "setpoint", "command", "control/"))


def test_reference_contract():
    pr = c.get("/api/v1/presets").json()
    assert set(pr) == {"hot", "cold", "direct"}
    for r in pr.values():
        j = c.post("/api/v1/simulate", json=r).json()
        assert {"furnace", "passes", "quench", "summary", "warnings", "model", "ml"} <= set(j) and j["quality_release"] is False
    assert len(c.post("/api/v1/sweep", json={"recipe": pr["hot"], "speeds": [12, 14, 16], "water": [180, 220]}).json()["cases"]) == 6
    assert c.post("/api/v1/mpc", json={"recipe": pr["hot"]}).json()["simulation_only"] is True
    t = c.get("/api/v1/fit/template").text
    assert c.post("/api/v1/fit", json={"csv_text": t}).json()["applied"] is False
    from metaltwin.core import demo_csv
    assert c.post("/api/v1/calibrate", json={"csv_text": demo_csv()}).json()["applied"] is False


@pytest.mark.parametrize("path,body", [
    ("simulate", {"side": -1}), ("simulate", {"unknown": 1}), ("sweep", {"speeds": [1.0] * 30, "water": [1.0] * 30}), ("fit", {"csv_text": "x,y\n1,2,3,4"}),
    ("plant/solve", {"nodes": [], "edges": []}), ("plant/solve", {"nodes": [{"id": "a b", "type": "x"}, {"id": "c", "type": "y"}], "edges": [{"source": "a", "target": "c"}]}),
    ("plant/sweep", {"plant": P["reroller"], "x": "NOPE.p", "x_values": [1, 2]})])
def test_bad_requests_are_422(path, body):
    r = c.post("/api/v1/" + path, json=body)
    assert r.status_code == 422 and "detail" in r.json()


def test_nan_and_oversize():
    assert c.post("/api/v1/simulate", content='{"side": NaN}', headers={"Content-Type": "application/json"}).status_code == 422
    assert c.post("/api/v1/fit", content="x" * 1_100_000).status_code == 413


def test_cors():
    h = {"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    assert c.options("/api/v1/simulate", headers=h).headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in c.options("/api/v1/simulate", headers={**h, "Origin": "https://evil.example"}).headers


def test_plant_endpoints_and_determinism():
    p = P["reroller"]
    assert c.post("/api/v1/plant/validate", json=p).json()["valid"] is True
    a, b = c.post("/api/v1/plant/solve", json=p), c.post("/api/v1/plant/solve", json=p)
    assert a.content == b.content and a.json()["status"] == "ok"
    for path, body in (("campaign", {"plant": p, "billets": 3}), ("dynamics", {"plant": p}), ("genealogy", p)):
        assert c.post("/api/v1/plant/" + path, json=body).status_code == 200
    t = c.post("/api/v1/shadow/template", json=p).text
    assert c.post("/api/v1/shadow/score", json={"plant": p, "csv_text": t}).json()["used"] > 0
    bad = json.loads(json.dumps(p)); bad["edges"].append({"source": "DSP", "target": "RHF", "share": 1})
    assert c.post("/api/v1/plant/validate", json=bad).json()["valid"] is False


def test_simultaneous_users_are_isolated():
    with ThreadPoolExecutor(6) as ex:
        out = list(ex.map(lambda s: c.post("/api/v1/simulate", json={"speed": s}).json()["summary"]["rate_t_h"], [8, 10, 12, 14, 16, 18] * 3))
    assert out[:6] == out[6:12] == out[12:] and out[0] < out[1] < out[5]
