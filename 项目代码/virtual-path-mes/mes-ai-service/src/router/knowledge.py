"""知识库管理 API — 文档上传 / 列表 / 详情 / 删除 / 检索 + 向量库状态"""

import logging
from pathlib import Path
from typing import Annotated, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from src.services.documents import (
    ALLOWED_EXTENSIONS,
    MAX_FILE_BYTES,
    KnowledgeDocumentStore,
    delete_document,
    save_upload,
    serialize,
)
from src.services.knowledge_base import KnowledgeBase
from src.services.vector_store import vector_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/kb", tags=["知识库管理"])

# 独立实例：搜索结果与 Agent 会话无关，仅读取文档索引
kb = KnowledgeBase()


class DocumentItem(BaseModel):
    id: str
    file_name: str
    title: str
    category: str = "通用文档"
    file_ext: str = ""
    file_size: int = 0
    char_count: int = 0
    chunk_count: int = 0
    vector_state: str = "pending"
    summary: str = ""
    uploaded_by: str = "default"
    create_time: str = ""
    upload_time: str = ""


class DocumentListResponse(BaseModel):
    success: bool = True
    total: int
    documents: List[DocumentItem]
    stats: dict = Field(default_factory=dict)


class UploadResponse(BaseModel):
    success: bool = True
    message: str = "上传成功"
    document: DocumentItem


class VectorStatusResponse(BaseModel):
    available: bool
    mode: str
    uri: str = ""
    collection: str = ""
    dimension: int = 0
    rows: int = 0
    error: Optional[str] = None
    embedding_provider: str = "hash"


class DeleteResponse(BaseModel):
    success: bool = True
    message: str = "已删除"


@router.get("/status", response_model=VectorStatusResponse)
async def kb_status():
    """知识库运行状态：向量库模式（server/lite/disabled）+ 已索引行数"""
    from src.services.embeddings import embedding_service

    status = vector_store.status()
    return VectorStatusResponse(
        available=status["available"],
        mode=status["mode"],
        uri=str(status.get("uri") or ""),
        collection=status.get("collection", ""),
        dimension=int(status.get("dimension") or 0),
        rows=int(status.get("rows") or 0),
        error=status.get("error"),
        embedding_provider=embedding_service.provider,
    )


@router.get("/documents", response_model=DocumentListResponse)
async def list_documents(keyword: str = Query("", description="按文件名/标题搜索"),
                         limit: int = Query(200, ge=1, le=1000)):
    """已上传文档列表（按上传时间倒序）"""
    store = KnowledgeDocumentStore()
    rows = store.list(keyword=keyword, limit=limit)
    documents = [DocumentItem(**serialize(r)) for r in rows]
    return DocumentListResponse(total=len(documents), documents=documents, stats=store.stats())


@router.post("/documents", response_model=UploadResponse)
async def upload_document(
    file: Annotated[UploadFile, File(description="知识库文档")],
    category: Annotated[str, Form()] = "通用文档",
    title: Annotated[str, Form()] = "",
    uploaded_by: Annotated[str, Form()] = "default",
):
    """上传知识库文档

    支持 txt / md / json / csv / pdf / docx；服务端解析正文并分块写入 Milvus，
    同时落 MySQL 元数据。向量库不可用时仍保留文档，TF-IDF 检索兜底。
    """
    filename = file.filename or ""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 {ext or '(无扩展名)'}，支持："
                   + "、".join(sorted(ALLOWED_EXTENSIONS)),
        )
    content = await file.read()
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"文件超过 {MAX_FILE_BYTES // (1024 * 1024)}MB 限制")

    try:
        row = save_upload(filename, content, uploaded_by=uploaded_by,
                          category=category or "通用文档", title=title)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # 磁盘/系统级错误
        logger.exception("上传知识库文档失败：%s", filename)
        raise HTTPException(status_code=500, detail=f"上传失败：{exc}") from exc

    message = "上传成功，已写入向量库" if row.get("vector_state") == "ready" else \
        "上传成功，向量库暂不可用（已保存原文，检索走关键词兜底）"
    return UploadResponse(message=message, document=DocumentItem(**serialize(row)))


@router.delete("/documents/{doc_id}", response_model=DeleteResponse)
async def remove_document(doc_id: str):
    """删除文档（逻辑删除元数据 + 清理 Milvus 向量与原文）"""
    if not delete_document(doc_id):
        raise HTTPException(status_code=404, detail="文档不存在")
    return DeleteResponse()


@router.post("/search")
async def search_documents(query: str, top_k: int = 3):
    """知识库检索（Milvus 语义 + TF-IDF 关键词）"""
    return kb.search(query, top_k=top_k)
