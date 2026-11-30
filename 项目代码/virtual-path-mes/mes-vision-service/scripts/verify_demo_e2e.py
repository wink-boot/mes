"""端到端验证：用 demo-images 重建档案并全量检测。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

import httpx

BASE = "http://localhost:8088/api/v1/vision"
MODEL_ID = "demo-v2"


def _env_secret() -> str:
    env = Path(__file__).resolve().parents[2] / ".env"
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.startswith("JWT_SECRET="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("找不到 JWT_SECRET")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token() -> str:
    secret = _env_secret()
    alg = {32: "HS256", 48: "HS384", 64: "HS512"}.get(len(secret.encode()), "HS512")
    mod = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
    header = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    payload = _b64(
        json.dumps({"sub": "1", "username": "admin", "exp": int(time.time()) + 3600}).encode()
    )
    sign = _b64(hmac.new(secret.encode(), f"{header}.{payload}".encode(), mod).digest())
    return f"{header}.{payload}.{sign}"


def main() -> int:
    headers = {"Authorization": f"Bearer {make_token()}"}
    root = Path(__file__).resolve().parents[1]
    normal = sorted((root / "demo-images/normal").glob("*.png"))
    defects = sorted((root / "demo-images/defect").glob("*.png"))
    print(f"正常样本 {len(normal)} 张，缺陷样本 {len(defects)} 张")

    with httpx.Client(base_url=BASE, headers=headers, timeout=120) as client:
        client.delete(f"/models/{MODEL_ID}")
        response = client.post("/models", json={"model_id": MODEL_ID, "name": "极片模拟 v2"})
        response.raise_for_status()

        for index in range(0, len(normal), 8):
            batch = normal[index : index + 8]
            files = [("files", (p.name, p.read_bytes(), "image/png")) for p in batch]
            r = client.post(f"/models/{MODEL_ID}/samples", files=files)
            r.raise_for_status()
            print(f"  上传 {r.json()}")

        r = client.post(f"/models/{MODEL_ID}/train")
        r.raise_for_status()
        print("训练已启动，等待 ...")
        started = time.time()
        while time.time() - started < 1800:
            status = client.get(f"/models/{MODEL_ID}/train").json()
            if status.get("status") in {"ready", "failed"}:
                print(f"  状态: {status.get('status')}")
                if status.get("status") == "failed":
                    print(status.get("log_tail"))
                    return 1
                break
            time.sleep(3)
        else:
            print("训练超时")
            return 1

        detail = client.get(f"/models/{MODEL_ID}").json()
        print(f"\n模型阈值: image_threshold={detail.get('image_threshold')}")

        print("\n--- 正常样本（未见过的样本应全部 OK）---")
        fp = 0
        for path in normal:
            r = client.post(
                "/predict",
                data={"model_id": MODEL_ID, "sensitivity": "0.5", "return_images": "false"},
                files={"file": (path.name, path.read_bytes(), "image/png")},
            )
            r.raise_for_status()
            body = r.json()
            mark = "NG(误判)" if body["is_anomaly"] else "OK"
            if body["is_anomaly"]:
                fp += 1
            print(f"  {path.name:<18} {mark:<8} score={body['pred_score']:.4f} raw={body['raw_score']:.3f}")

        print("\n--- 缺陷样本（应全部 NG）---")
        missed = []
        for path in defects:
            r = client.post(
                "/predict",
                data={"model_id": MODEL_ID, "sensitivity": "0.5", "return_images": "false"},
                files={"file": (path.name, path.read_bytes(), "image/png")},
            )
            r.raise_for_status()
            body = r.json()
            if not body["is_anomaly"]:
                missed.append(path.name)
            print(
                f"  {path.name:<18} {'NG' if body['is_anomaly'] else 'OK(漏检)':<10} "
                f"score={body['pred_score']:.4f} area={body['defect_area_ratio']:.3f}"
            )

        print(f"\n正常样本误判: {fp}/{len(normal)}")
        print(f"缺陷漏检: {len(missed)}/{len(defects)} {missed}")
        return 0 if fp == 0 and not missed else 1


if __name__ == "__main__":
    raise SystemExit(main())
