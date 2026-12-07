import anyio
import httpx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from fastapi.responses import Response

from app.middleware.upload_limit import UploadBodyLimitMiddleware


def test_upload_body_limit_rejects_large_requests_before_route_processing() -> None:
    app = FastAPI()
    app.add_middleware(
        UploadBodyLimitMiddleware,
        max_body_size_bytes=8,
        upload_path="/api/v1/knowledge-documents",
    )

    @app.post("/api/v1/knowledge-documents")
    async def upload(request: Request) -> Response:
        return Response(content=await request.body())

    with TestClient(app) as client:
        accepted = client.post("/api/v1/knowledge-documents", content=b"12345678")
        rejected = client.post("/api/v1/knowledge-documents", content=b"123456789")
        unrelated = client.post("/other", content=b"123456789")

    assert accepted.status_code == 200
    assert accepted.content == b"12345678"
    assert rejected.status_code == 413
    assert rejected.json()["error"]["code"] == "upload_too_large"
    assert unrelated.status_code == 404


def test_upload_body_limit_also_rejects_chunked_requests() -> None:
    app = FastAPI()
    app.add_middleware(
        UploadBodyLimitMiddleware,
        max_body_size_bytes=8,
        upload_path="/api/v1/knowledge-documents",
    )

    @app.post("/api/v1/knowledge-documents")
    async def upload(request: Request) -> Response:
        return Response(content=await request.body())

    async def send_chunked_body() -> httpx.Response:
        async def chunks():
            yield b"1234"
            yield b"56789"

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.post(
                "/api/v1/knowledge-documents",
                content=chunks(),
            )

    response = anyio.run(send_chunked_body)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "upload_too_large"
