"""视觉服务单元测试（不依赖 torch：推理与训练被替换为桩）。

运行：  cd mes-vision-service && pytest tests/ -q
"""
from __future__ import annotations

import base64
import io
import json

import pytest

pytest.importorskip("fastapi", reason="需要安装 fastapi 及服务依赖")

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from src.app import create_app  # noqa: E402
from src.config import Settings  # noqa: E402
from src.vision.detector import DetectionResult, ModelLoadError  # noqa: E402
from src.vision.store import ModelMeta, ModelNotFoundError, ModelStateError, ModelStore  # noqa: E402

JWT_SECRET = "test-secret-at-least-32-chars-long-xxxx"


# ---------- 工具 ----------


def make_token(secret: str = JWT_SECRET) -> str:
    """生成一个与 security.decode_jwt 兼容的 HS256 token。"""
    import hashlib
    import hmac
    import time

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = b64(json.dumps({"sub": "tester", "exp": int(time.time()) + 3600}).encode())
    signature = b64(hmac.new(secret.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


def png_bytes(color=(120, 120, 120), size=(64, 48)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture()
def settings(tmp_path):
    return Settings(models_dir=tmp_path / "models", min_samples=2, max_upload_mb=2)


@pytest.fixture()
def app(monkeypatch, settings):
    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)
    application = create_app(settings)
    application.state.detector.reset_for_tests()
    return application


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        test_client.headers.update({"Authorization": f"Bearer {make_token()}"})
        yield test_client


# ---------- 鉴权与健康 ----------


def test_health_is_public(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_models_requires_token(app):
    with TestClient(app) as anonymous:
        assert anonymous.get("/api/v1/vision/models").status_code == 401


def test_bad_signature_rejected(client, monkeypatch):
    response = client.get(
        "/api/v1/vision/models",
        headers={"Authorization": f"Bearer {make_token('another-secret-32-chars-long-yyyy')}"},
    )
    assert response.status_code == 401


# ---------- store ----------


def test_store_rejects_path_traversal(settings):
    store = ModelStore(settings.models_dir)
    with pytest.raises(ValueError):
        store.model_dir("../etc")
    with pytest.raises(ValueError):
        store.model_dir("BadId")
    assert store.model_dir("coating-01").name == "coating-01"


def test_store_meta_roundtrip_atomic(settings):
    store = ModelStore(settings.models_dir)
    meta = ModelMeta(model_id="m1", name="测试", backbone="wide_resnet50_2")
    store.save_meta(meta)
    loaded = store.load_meta("m1")
    assert loaded.name == "测试"
    # 不应留下临时文件
    leftovers = [p.name for p in store.model_dir("m1").iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_add_sample_dedup_and_convert(settings):
    store = ModelStore(settings.models_dir)
    store.create("m1", "模型", "wide_resnet50_2")
    data = png_bytes()
    name, reason = store.add_sample("m1", "a.png", data, max_bytes=2 * 1024 * 1024)
    assert reason is None and name.endswith(".png")
    _, reason_dup = store.add_sample("m1", "b.png", data, max_bytes=2 * 1024 * 1024)
    assert reason_dup is not None and "重复" in reason_dup
    _, reason_big = store.add_sample("m1", "c.png", data, max_bytes=10)
    assert reason_big is not None
    _, reason_type = store.add_sample("m1", "d.txt", b"not an image", max_bytes=1024)
    assert reason_type is not None


def test_uploading_sample_invalidates_ready_model(settings):
    store = ModelStore(settings.models_dir)
    store.create("m1", "模型", "wide_resnet50_2")
    meta = store.load_meta("m1")
    meta.status = "ready"
    store.save_meta(meta)
    store.add_sample("m1", "a.png", png_bytes(), max_bytes=1024 * 1024)
    assert store.load_meta("m1").status == "draft"


def test_delete_training_model_refused(settings):
    store = ModelStore(settings.models_dir)
    store.create("m1", "模型", "wide_resnet50_2")
    store.set_status("m1", "training")
    with pytest.raises(ModelStateError):
        store.delete("m1")


def test_missing_model_raises(settings):
    store = ModelStore(settings.models_dir)
    with pytest.raises(ModelNotFoundError):
        store.load_meta("nope")


# ---------- API ----------


def test_create_list_get_delete_model(client):
    created = client.post(
        "/api/v1/vision/models",
        json={"model_id": "coating-01", "name": "涂布极片"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "draft"
    assert body["sample_count"] == 0

    # 重复创建 -> 409
    assert client.post(
        "/api/v1/vision/models", json={"model_id": "coating-01", "name": "重复"}
    ).status_code == 409

    # 非法 id -> 422（Pydantic 校验）
    assert client.post(
        "/api/v1/vision/models", json={"model_id": "../x", "name": "非法"}
    ).status_code == 422

    listing = client.get("/api/v1/vision/models").json()
    assert listing["total"] == 1
    assert listing["models"][0]["model_id"] == "coating-01"

    assert client.get("/api/v1/vision/models/coating-01").status_code == 200
    assert client.get("/api/v1/vision/models/unknown").status_code == 404

    assert client.delete("/api/v1/vision/models/coating-01").status_code == 204
    assert client.get("/api/v1/vision/models/coating-01").status_code == 404


def test_upload_samples_endpoint(client):
    client.post("/api/v1/vision/models", json={"model_id": "m1", "name": "模型"})
    files = [("files", ("a.png", png_bytes((10, 20, 30)), "image/png")),
             ("files", ("b.png", png_bytes((40, 50, 60)), "image/png")),
             ("files", ("bad.txt", b"hello", "text/plain"))]
    response = client.post("/api/v1/vision/models/m1/samples", files=files)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["accepted"]) == 2
    assert body["rejected"]
    assert body["sample_count"] == 2

    listed = client.get("/api/v1/vision/models/m1/samples").json()
    assert listed["total"] == 2

    name = listed["samples"][0]["name"]
    thumb = client.get(f"/api/v1/vision/models/m1/samples/{name}/thumbnail")
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/jpeg"

    assert client.delete(f"/api/v1/vision/models/m1/samples/{name}").status_code == 204
    assert client.get("/api/v1/vision/models/m1/samples").json()["total"] == 1


def test_train_rejects_too_few_samples(client):
    client.post("/api/v1/vision/models", json={"model_id": "m1", "name": "模型"})
    client.post(
        "/api/v1/vision/models/m1/samples",
        files=[("files", ("a.png", png_bytes(), "image/png"))],
    )
    response = client.post("/api/v1/vision/models/m1/train")
    assert response.status_code == 400
    assert "样本不足" in response.json()["detail"]


def test_predict_on_untrained_model_conflicts(client):
    client.post("/api/v1/vision/models", json={"model_id": "m1", "name": "模型"})
    response = client.post(
        "/api/v1/vision/predict",
        data={"model_id": "m1"},
        files={"file": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 409


def test_predict_returns_scores(app, client, monkeypatch):
    client.post("/api/v1/vision/models", json={"model_id": "m1", "name": "模型"})
    # 伪造一个 ready 模型
    store: ModelStore = app.state.store
    meta = store.load_meta("m1")
    meta.status = "ready"
    meta.model_version = "123"
    store.save_meta(meta)

    def fake_predict(self, model_meta, image_bytes, sensitivity=0.5, return_images=True):
        return DetectionResult(
            pred_score=0.87,
            raw_score=0.31,
            threshold=1 - sensitivity,
            sensitivity=sensitivity,
            is_anomaly=True,
            defect_area_ratio=0.05,
            latency_ms=12.3,
            image_width=64,
            image_height=48,
            overlay_png_base64="b3ZlcmxheQ==" if return_images else None,
        )

    monkeypatch.setattr("src.vision.detector.Detector.predict", fake_predict)

    response = client.post(
        "/api/v1/vision/predict",
        data={"model_id": "m1", "sensitivity": "0.7"},
        files={"file": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_anomaly"] is True
    assert body["threshold"] == pytest.approx(0.3, abs=1e-6)
    assert body["model_version"] == "123"
    assert body["overlay_png_base64"] == "b3ZlcmxheQ=="

    # return_images=false 时省略图片字段
    response2 = client.post(
        "/api/v1/vision/predict",
        data={"model_id": "m1", "return_images": "false"},
        files={"file": ("a.png", png_bytes(), "image/png")},
    )
    assert response2.status_code == 200
    assert response2.json()["overlay_png_base64"] is None


def test_predict_maps_load_error_to_503(app, client, monkeypatch):
    client.post("/api/v1/vision/models", json={"model_id": "m1", "name": "模型"})
    meta = app.state.store.load_meta("m1")
    meta.status = "ready"
    app.state.store.save_meta(meta)

    def boom(self, model_meta, image_bytes, sensitivity=0.5, return_images=True):
        raise ModelLoadError("checkpoint 损坏")

    monkeypatch.setattr("src.vision.detector.Detector.predict", boom)
    response = client.post(
        "/api/v1/vision/predict",
        data={"model_id": "m1"},
        files={"file": ("a.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 503


def test_status_endpoint_public(client):
    body = client.get("/api/v1/vision/status").json()
    assert body["service"] == "mes-vision-service"
    assert body["model_count"] == 0
