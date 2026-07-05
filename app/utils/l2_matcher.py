"""L2 向量化语义匹配工具类。

从 MinIO 加载全部 AGENTS-*.md 记忆文件，通过 BAAI Embedding 向量化
比对当前查询与历史查询，命中后从 MySQL 获取完整 SQL 作为参考。

设计原则：
- 各步骤方法独立可测（参考 test/l2_match_test.py 结构）
- 读取全部日期的 AGENTS-*.md 文件（而非仅当天），提高命中率
- 任何异常静默降级，不中断主流程

用法：
    from minio import Minio
    from app.utils.l2_matcher import L2Matcher

    mc = Minio(endpoint=..., access_key=..., secret_key=..., secure=False)
    matcher = L2Matcher(mc, bucket_name="data-agent", threshold=0.75)
    sql = await matcher.match("统计华南地区总金额和总销量")
"""

from __future__ import annotations

import json
import re
from typing import Optional

import numpy as np
from minio import Minio

from app.clients.embedding_client_manager import embedding_manager
from app.clients.mysql_client_manager import mysql_client_manager_meta
from app.core.log import logger
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository


class L2Matcher:
    """L2 向量化语义匹配器。

    Attributes:
        _mc: MinIO 客户端
        _bucket: Bucket 名称
        _threshold: cosine 相似度阈值（默认 0.75）
    """

    def __init__(self, minio_client: Minio, bucket_name: str, threshold: float = 0.75):
        self._mc = minio_client
        self._bucket = bucket_name
        self._threshold = threshold

    # ── 步骤 1：加载记忆文件 ──────────────────────────────────

    def load_memory_files(self) -> dict[str, list[str]]:
        """从 MinIO 加载全部 AGENTS-*.md 记忆文件。

        遍历 memories/ 前缀下所有对象，筛选格式如 AGENTS-YYYY-MM-DD.md 的文件，
        解码 JSON 中的 content 字段（纯文本行列表）。

        Returns:
            {文件路径: [行文本列表]}，文件不存在或无匹配时返回空 dict
        """
        files: dict[str, list[str]] = {}

        if not self._mc.bucket_exists(self._bucket):
            logger.debug("L2: MinIO bucket 不存在: {}", self._bucket)
            return files

        try:
            for obj in self._mc.list_objects(self._bucket, prefix="memories/", recursive=False):
                if obj.is_dir:
                    continue
                if "AGENTS-" not in obj.object_name or not obj.object_name.endswith(".md"):
                    continue
                try:
                    resp = self._mc.get_object(self._bucket, obj.object_name)
                    raw = resp.read()
                    resp.close()
                    data = json.loads(raw.decode("utf-8"))
                    lines = data.get("content", [])
                    if lines:
                        files[f"/{obj.object_name}"] = lines
                except Exception:
                    continue
        except Exception as e:
            logger.warning("L2: 加载 MinIO 记忆文件失败: {}", e)

        return files

    # ── 步骤 2：解析条目 ──────────────────────────────────────

    @staticmethod
    def parse_entries(files: dict[str, list[str]]) -> dict[str, str]:
        """从记忆文件中解析 {历史查询文本 → task_id} 映射。

        记忆文件格式每行：
            | 查询文本          | task_xxxxxxxxxxxx |
            | 另一条查询         | task_yyyyyyyyyyyy |

        Args:
            files: load_memory_files() 返回的 {路径: [行列表]}

        Returns:
            {查询文本: task_id}，按文件路径排序保证可重复性
        """
        entries: dict[str, str] = {}
        for path in sorted(files.keys()):
            for line in files[path]:
                m = re.match(r"\|\s*(.+?)\s*\|\s*(task_[a-f0-9]+)\s*\|", line.strip())
                if m:
                    entries[m.group(1).strip()] = m.group(2).strip()
        return entries

    # ── 步骤 3：计算相似度 ────────────────────────────────────

    async def compute_similarities(
        self,
        query: str,
        entries: dict[str, str],
    ) -> list[tuple[str, float]]:
        """计算当前查询与所有历史查询的 cosine 相似度。

        使用 BAAI Embedding 批量向量化（当前查询 + 全部历史查询），
        然后执行批量 cosine 计算并降序排列。

        Args:
            query: 当前用户查询文本
            entries: parse_entries() 返回的 {查询文本: task_id}

        Returns:
            [(历史查询文本, cosine 相似度), ...]，按相似度降序
        """
        hist_queries = list(entries.keys())
        if not hist_queries:
            return []

        # 批量向量化：当前查询第一，历史查询紧随其后
        all_texts = [query.strip()] + hist_queries
        embeddings = await embedding_manager.batch_vectorization(all_texts)

        query_vec = np.array(embeddings[0])
        hist_vecs = np.array(embeddings[1:])

        # 批量 cosine: (A·B) / (|A| × |B|)
        query_norm = np.linalg.norm(query_vec)
        hist_norms = np.linalg.norm(hist_vecs, axis=1)
        cosine_sims = np.dot(hist_vecs, query_vec) / (hist_norms * query_norm + 1e-10)

        results = [(hist_queries[i], float(cosine_sims[i])) for i in range(len(hist_queries))]
        results.sort(key=lambda x: x[1], reverse=True)
        return results

    # ── 步骤 4：获取最佳 SQL ──────────────────────────────────

    async def fetch_best_sql(
        self,
        results: list[tuple[str, float]],
        entries: dict[str, str],
    ) -> str | None:
        """从 MySQL 反查最高相似度历史查询对应的完整 SQL。

        Args:
            results: compute_similarities() 返回的排序结果
            entries: {查询文本: task_id}

        Returns:
            完整 SQL 文本，未命中或查询失败时返回 None
        """
        if not results:
            logger.info("L2 向量匹配: 无历史条目可供匹配")
            return None

        best_query, best_score = results[0]

        # 阈值判断
        if best_score < self._threshold:
            logger.info(
                "L2 向量匹配: 未命中 (cosine={:.3f}, 阈值={:.0%}), 候选=\"{}\"",
                best_score, self._threshold, best_query,
            )
            return None

        # 通过 task_id 反查完整 SQL
        task_id = entries.get(best_query)
        if not task_id:
            logger.warning("L2 向量匹配: 查询 \"{}\" 无对应 task_id", best_query)
            return None

        if mysql_client_manager_meta.session_factory is None:
            mysql_client_manager_meta.init()
        async with mysql_client_manager_meta.session_factory() as session:
            repo = ChatMysqlRepository(session)
            msg = await repo.get_by_task_id(task_id)

        if msg is None or not msg.sql_text:
            logger.warning("L2 向量匹配: task_id={} 的 SQL 为空", task_id)
            return None

        logger.info(
            "L2 向量匹配命中: cosine={:.3f}, \"{}\" → task_id={}, SQL长度={}",
            best_score, best_query, task_id, len(msg.sql_text),
        )
        return msg.sql_text

    # ── 完整匹配流程 ──────────────────────────────────────────

    async def match(self, query: str) -> str | None:
        """执行完整 L2 匹配：加载→解析→计算→获取。

        Args:
            query: 用户查询文本

        Returns:
            命中时返回历史参考 SQL，否则返回 None
        """
        try:
            files = self.load_memory_files()
            if not files:
                logger.debug("L2: MinIO 中无记忆文件")
                return None

            entries = self.parse_entries(files)
            if not entries:
                logger.debug("L2: 记忆文件中无有效条目")
                return None

            results = await self.compute_similarities(query, entries)
            return await self.fetch_best_sql(results, entries)
        except Exception as e:
            logger.warning("L2 向量匹配失败: {}", e)
            return None


__all__ = ["L2Matcher"]
