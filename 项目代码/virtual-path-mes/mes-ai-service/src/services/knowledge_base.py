"""RAG 知识库 — 设备手册 / 质检标准 / 工艺文档检索

检索链路（按优先级）：
1. Milvus 向量库（分块级 COSINE 近邻召回，覆盖用户上传的文档）
2. TF-IDF 关键词检索（内置种子文档 + knowledge/ 目录 + 已上传文档全文）

上传文档写入 Milvus 由 `documents.py` 负责；本模块只做「读」。
"""

import json
import logging
import math
import os
import re
import threading
from typing import List, Dict, Optional
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    import numpy as np
    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent.parent / "knowledge"


def _simple_tokenize(text: str) -> List[str]:
    """中文按词切分（二元词袋 + 单字），英文按单词"""
    text = (text or "").lower()
    tokens = re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]', text)
    if not tokens:
        return []
    # 中文相邻双字组合，增强语义
    cjk = [t for t in tokens if re.fullmatch(r'[\u4e00-\u9fff]', t)]
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)] if len(cjk) >= 2 else []
    words = [t for t in tokens if not re.fullmatch(r'[\u4e00-\u9fff]', t)]
    return words + cjk + bigrams


def _compute_tfidf_scores(query_tokens: List[str], doc_tokens_list: List[List[str]]) -> List[List[float]]:
    """TF-IDF 加权相似度：query 词频 × idf，双字词权重加倍"""
    df: Dict[str, int] = {}
    for tokens in doc_tokens_list:
        for t in set(tokens):
            df[t] = df.get(t, 0) + 1
    n = max(len(doc_tokens_list), 1)

    q_counts: Dict[str, int] = {}
    for t in query_tokens:
        q_counts[t] = q_counts.get(t, 0) + 1

    doc_scores: List[List[float]] = []
    for tokens in doc_tokens_list:
        counts: Dict[str, int] = {}
        for t in tokens:
            counts[t] = counts.get(t, 0) + 1
        total = max(len(tokens), 1)
        scores = []
        for t, qf in q_counts.items():
            if t in counts:
                idf = math.log((n + 1) / (df.get(t, 0) + 0.5))
                tf = counts[t] / total
                weight = 2.0 if (len(t) == 2 and any('\u4e00' <= c <= '\u9fff' for c in t)) else 1.0
                scores.append(qf * tf * idf * weight)
        doc_scores.append(scores)
    return doc_scores


def _compute_similarity(query_tokens: List[str], doc_tokens_list: List[List[str]], title_tokens: List[List[str]]) -> List[float]:
    """带标题重排的相关性评分"""
    body_scores = _compute_tfidf_scores(query_tokens, doc_tokens_list)
    title_scores = _compute_tfidf_scores(query_tokens, title_tokens)
    results = []
    for bs, ts in zip(body_scores, title_scores):
        score = sum(bs)
        if ts:
            score += sum(ts) * 2.0  # 标题命中权重加倍
        results.append(score)
    return results


DEFAULT_DOCUMENTS = [
    {
        "id": "doc-device-001",
        "title": "涂布机操作与烘箱温度管理手册",
        "category": "设备手册",
        "content": """涂布机操作规范：
1. 开机前确认浆料黏度、固含量在工艺范围内，检查 NMP 回收与排风系统
2. 涂布前先做首件面密度确认，合格后方可连续涂布
3. 面密度控制在 16.0-20.0 mg/cm²（LFP 标称 18.0），单面偏差 ±1.5% 以内
4. 涂布烘箱温度按温区设定：一段 85-95°C、二段 95-105°C、三段 105-110°C
5. 涂布速度 20-60 m/min，提速前先确认极片表干状态
6. 发现极片开裂、掉料、边缘厚边立即停机，记录面密度趋势
7. 每 2 小时测一次面密度，每班清理一次涂布辊与刮刀""",
    },
    {
        "id": "doc-device-002",
        "title": "设备温度异常处理指南",
        "category": "设备手册",
        "content": """设备温度异常处理流程：
一、轻微偏高（超出设定上限 5-10°C）
  1. 检查温控回路与热电偶是否漂移
  2. 检查加热功率输出与冷却循环是否正常
  3. 适当降低运行速度或节拍 10%-20%
  4. 持续监控 30 分钟并记录趋势

二、严重偏高（超出设定上限 10°C 以上）
  1. 立即停机，切断加热并保持强制排风
  2. 涂布机重点排查烘箱风机、NMP 回收冷凝器是否堵塞
  3. 卷绕机重点排查伺服电机负载与张力控制器
  4. 化成柜重点排查温控板与风道，防止热失控
  5. 联系设备工程师，记录异常时间与温度曲线

三、预防措施
  1. 定期校准热电偶与温控表
  2. 定期清理风道、过滤网与换热器
  3. 避免长时间满负荷运行""",
    },
    {
        "id": "doc-quality-001",
        "title": "电芯产品质量检验标准",
        "category": "质检标准",
        "content": """电芯产品质量检验标准（QMS-2026）：
一、前段（极片）IPQC
  1. 涂布面密度 16.0-20.0 mg/cm²（标称 18.0），单面偏差 ±1.5%
  2. 压实密度 2.40-2.70 g/cm³（LFP 体系）
  3. 极片毛刺高度 ≤ 0.020 mm，无卷边、无掉料
  4. 分切宽度公差 ±0.3 mm

二、中段（装配）IPQC
  1. 卷绕张力 8-15 N，卷芯对齐度 ≤ 0.3 mm
  2. 激光焊接功率 1500-3000 W（标称 2200），焊接拉力按规定值下限判定，无虚焊
  3. 电芯烘烤后水分含量 ≤ 300 ppm
  4. 注液量 380-420 g（314Ah 方形电芯），注液后静置时间按工艺卡执行
  5. 焊接虚焊排查：查激光器功率衰减与光斑、焊接压力与下压量、极耳与壳体表面清洁度、
     焊接速度与功率设定；虚焊电芯一律判 FAILED 并隔离，不得流入注液工序

三、后段（化成/分容）FQC
  1. 化成电流 0.05-0.20 C，化成温度 25-45°C
  2. 开路电压 OCV：与额定电压偏差 ≤ 20 mV
  3. 交流内阻 IR：≤ 额定值 1.2 倍
  4. 容量：不低于额定容量 98%，按容量分档入库

四、PACK 段 OQC
  1. 模组压差 ≤ 30 mV
  2. 气密性按 IP67 要求，泄漏率不超标
  3. 绝缘耐压测试合格
  4. 抽样标准：正常检验 AQL 1.0，加严 AQL 0.65""",
    },
    {
        "id": "doc-quality-002",
        "title": "SPC 统计分析标准",
        "category": "质检标准",
        "content": """统计过程控制（SPC）标准：
一、控制图选择
  1. 计量型数据：X̄-R 图或 X̄-S 图（面密度、压实密度、OCV、IR 均按计量型）
  2. 计数型数据：p 图或 u 图（极片毛刺不良率、焊接虚焊率）

二、判异准则
  1. 一点超出控制限
  2. 连续 7 点在同一侧
  3. 连续 7 点上升或下降（面密度持续漂移的典型信号）
  4. 连续 3 点中有 2 点接近控制限
  5. 连续 5 点中有 4 点在中心线同侧

三、过程能力
  1. Cp ≥ 1.33：过程能力充分，可正常生产
  2. 1.0 ≤ Cp < 1.33：过程能力尚可，需加密监控
  3. Cp < 1.0：过程能力不足，需停机调整

四、电池厂重点监控项
  1. 涂布面密度：控制图 + 每 2 小时手工抽测比对
  2. 化成容量：按班次做分布直方图，看分档比例漂移
  3. 内阻 IR：与容量做散点，识别批次性异常""",
    },
    {
        "id": "doc-workorder-001",
        "title": "工单管理规范",
        "category": "业务流程",
        "content": """工单管理规范：
一、工单类型
  1. 生产工单：电芯 / 模组 / PACK 批量生产
  2. 维修工单：设备故障维修
  3. 质检工单：产品质量检验

二、工单状态流转
  CREATED → RELEASED → IN_PROGRESS → COMPLETED → CLOSED

三、工单优先级
  HIGH：主机厂紧急交付或设备故障，需立即处理
  MEDIUM：正常生产计划
  LOW：可延期任务

四、电池厂工单关键约束
  1. 工单必须绑定电池型号与工艺模板（如 314Ah 方形储能电芯对应电芯前段/中段/后段工艺）
  2. 化成 / 分容工单必须记录 OCV、IR、容量三项结果，缺项不得完工
  3. 同一批电芯必须使用同一卷极片，跨卷需拆分批次
  4. 工单关闭条件：产品已全部完工、质检已通过、数据已录入系统""",
    },
    {
        "id": "doc-maintenance-001",
        "title": "设备维护保养计划",
        "category": "设备手册",
        "content": """2026年度设备维护保养计划：
一、日常维护（每班）
  1. 清洁涂布辊、刮刀与过辊，检查极片走带是否跑偏
  2. 检查卷绕机张力与对齐度，清理焊接机焊头
  3. 记录运行参数与首件检验结果

二、周维护（每周五）
  1. 清洁涂布烘箱风道与 NMP 回收过滤网
  2. 检查化成柜、分容柜风道与温控板
  3. 检查电气线路与接地，紧固松动螺栓

三、月维护（每月末）
  1. 校准涂布面密度测量仪与温控热电偶
  2. 检查辊压机辊面与辊缝压力传感器
  3. 润滑传动部件，更换磨损的密封件

四、年维护（每年12月）
  1. 全面精度检测与量具校准
  2. 更换磨损部件（焊头、刮刀、过辊轴承）
  3. 系统软件升级与数据备份演练""",
    },
]


class KnowledgeBase:
    """轻量级 RAG 知识库 — 基于关键词检索的设备手册和质检标准"""

    def __init__(self, kb_dir: Optional[str] = None):
        self.documents: List[Dict] = []
        self.index: List[List[str]] = []
        self.title_index: List[List[str]] = []
        # 检索与刷新可能来自不同请求线程，用读锁保护 document/index 的原子替换
        self._lock = threading.RLock()
        self._kb_dir = kb_dir
        # 已上传文档（知识库管理页）的版本号，变化时重建 TF-IDF 索引
        self._uploaded_version = -1

        # 内置种子文档（系统默认手册/标准）
        self.documents = list(DEFAULT_DOCUMENTS)

        # 外部知识目录扩展（按 id 去重，用户自定义文档优先）
        kb_path = Path(kb_dir) if kb_dir else KNOWLEDGE_DIR
        if kb_path.exists():
            self._load_from_dir(kb_path)

        self._build_index()
        logger.info(f"知识库初始化完成，共 {len(self.documents)} 篇文档（内置 + 自定义）")

    def _load_from_dir(self, kb_dir: Path):
        existing_ids = {d.get("id") for d in self.documents}

        def _add(doc: Dict):
            doc_id = doc.get("id")
            if doc_id and doc_id in existing_ids:
                # 自定义文档覆盖内置同名文档
                self.documents = [d for d in self.documents if d.get("id") != doc_id]
            self.documents.append(doc)
            if doc_id:
                existing_ids.add(doc_id)

        for fpath in kb_dir.glob("*.json"):
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        for doc in data:
                            if isinstance(doc, dict):
                                _add(doc)
                    elif isinstance(data, dict):
                        _add(data)
            except Exception as e:
                logger.warning(f"加载知识库文件失败 {fpath}: {e}")
        for fpath in kb_dir.glob("*.txt"):
            try:
                title = fpath.stem
                _add({
                    "id": f"doc-{title}",
                    "title": title,
                    "category": "通用文档",
                    "content": fpath.read_text(encoding="utf-8"),
                })
            except Exception as e:
                logger.warning(f"加载知识库文件失败 {fpath}: {e}")

    def _build_index(self):
        self.index = []
        self.title_index = []
        for doc in self.documents:
            self.index.append(_simple_tokenize(doc.get("content", "")))
            self.title_index.append(_simple_tokenize(doc.get("title", "")))

    def add_document(self, doc: Dict):
        """追加一篇文档（上传完成后即时生效，无需重启服务）"""
        with self._lock:
            self.documents.append(doc)
            self.index.append(_simple_tokenize(doc.get("content", "")))
            self.title_index.append(_simple_tokenize(doc.get("title", "")))

    # ------------------------------------------------------------ 上传文档同步

    def refresh_uploaded_documents(self) -> int:
        """把「知识库管理」中上传的文档并入 TF-IDF 索引。

        仅在版本号变化时重建，避免每次检索都读盘。返回当前已纳入的上传文档数。
        """
        try:
            from src.services import documents as doc_module

            version = doc_module.uploaded_version()
        except Exception as exc:  # 模块不可用时不阻塞检索
            logger.debug("读取上传文档版本失败：%s", exc)
            return 0
        if version == self._uploaded_version:
            return sum(1 for d in self.documents if d.get("source") == "upload")

        try:
            uploaded = doc_module.uploaded_documents_for_rag()
        except Exception as exc:
            logger.warning("加载上传文档失败：%s", exc)
            return 0

        with self._lock:
            if version == self._uploaded_version:
                return sum(1 for d in self.documents if d.get("source") == "upload")
            customs = [d for d in self.documents if d.get("source") != "upload"]
            merged = []
            for doc in uploaded:
                merged.append({
                    "id": doc.get("id"),
                    "title": doc.get("title") or doc.get("id"),
                    "category": doc.get("category") or "通用文档",
                    "content": doc.get("content", ""),
                    "source": "upload",
                })
            self.documents = customs + merged
            self._build_index()
            self._uploaded_version = version
            logger.info("知识库已同步上传文档 %d 篇，当前共 %d 篇", len(merged), len(self.documents))
            return len(merged)

    # ------------------------------------------------------------ 检索

    def _rank(self, query: str) -> List[tuple]:
        with self._lock:
            index = list(self.index)
            title_index = list(self.title_index)
        query_tokens = _simple_tokenize(query)
        scores = _compute_similarity(query_tokens, index, title_index)
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        return [(idx, score) for idx, score in ranked if score > 0]

    def _vector_search(self, query: str, top_k: int = 3) -> List[Dict]:
        """Milvus 向量检索；不可用时返回空列表（由 TF-IDF 兜底）"""
        try:
            from src.services.embeddings import embedding_service
            from src.services.vector_store import vector_store

            if not vector_store.available and not vector_store.ensure_ready():
                return []
            vector = embedding_service.embed_one(query)
            hits = vector_store.search(vector, top_k=top_k)
        except Exception as exc:
            logger.debug("向量检索不可用：%s", exc)
            return []

        results = []
        for hit in hits:
            if hit.get("score", 0) <= 0:
                continue
            results.append({
                "id": hit.get("id"),
                "title": hit.get("title", ""),
                "category": hit.get("category", ""),
                "content": (hit.get("content") or "")[:500],
                "score": hit.get("score", 0.0),
                "source": "milvus",
            })
        return results

    def _tfidf_search(self, query: str, top_k: int = 3) -> List[Dict]:
        ranked = self._rank(query)
        results = []
        for idx, score in ranked[:top_k]:
            doc = self.documents[idx]
            results.append({
                "id": doc["id"],
                "title": doc["title"],
                "category": doc.get("category", ""),
                "content": doc["content"][:500],
                "score": round(score, 3),
                "source": doc.get("source", "builtin"),
            })
        return results

    def search(self, query: str, top_k: int = 3) -> Dict:
        """知识检索：Milvus 语义召回 + TF-IDF 关键词召回

        两路召回分数尺度不同（COSINE vs TF-IDF 累加），直接用原始分混排会让
        TF-IDF 天然占优，因此采用倒数排名融合（RRF）：score = Σ 1/(k + rank)。
        """
        self.refresh_uploaded_documents()
        # 多取一些候选，融合后再截断
        candidate_k = max(top_k * 3, 10)
        vector_hits = self._vector_search(query, top_k=candidate_k)
        tfidf_hits = self._tfidf_search(query, top_k=candidate_k)

        rrf_k = 60
        fused: Dict[str, Dict] = {}
        for weight, hits in ((1.2, vector_hits), (1.0, tfidf_hits)):
            for rank, item in enumerate(hits):
                key = item.get("id")
                if not key:
                    continue
                entry = fused.setdefault(key, {**item, "_rrf": 0.0, "_eff_score": item.get("score", 0.0),
                                               "_sources": []})
                entry["_rrf"] += weight / (rrf_k + rank + 1)
                entry["_sources"].append(item.get("source", ""))
                # 展示分数取两路中较大者（便于用户感知相关性）
                entry["_eff_score"] = max(entry["_eff_score"], item.get("score", 0.0))

        ranked = sorted(fused.values(), key=lambda r: r["_rrf"], reverse=True)[:top_k]
        max_rrf = ranked[0]["_rrf"] if ranked else 1.0
        results = []
        for item in ranked:
            results.append({
                "id": item.get("id"),
                "title": item.get("title", ""),
                "category": item.get("category", ""),
                "content": (item.get("content") or "")[:500],
                # 展示分：归一化融合分（两路召回分数尺度不同，原始分不可横向比较）
                "score": round(float(item["_rrf"]) / max_rrf, 3) if max_rrf else 0.0,
                "raw_score": round(float(item["_eff_score"]), 3),
                "rrf": round(float(item["_rrf"]), 4),
                "source": "+".join(sorted({s for s in item["_sources"] if s})),
            })

        return {
            "success": True,
            "query": query,
            "results": results,
            "total": len(results),
            "retriever": "milvus+tfidf" if vector_hits else "tfidf",
        }

    def retrieve_context(self, query: str, top_k: int = 2) -> str:
        """将最相关文档拼接为可直接注入 LLM 的上下文文本"""
        result = self.search(query, top_k=top_k)
        if not result.get("results"):
            return ""
        parts = ["【知识库参考】"]
        for doc in result["results"]:
            parts.append(f"- 《{doc['title']}》({doc.get('category', '')}): {doc['content'][:400]}")
        return "\n".join(parts)

    def get_all_categories(self) -> List[str]:
        cats = set()
        for doc in self.documents:
            cat = doc.get("category", "未分类")
            cats.add(cat)
        return sorted(cats)
