"""从 PostgreSQL 提取高价值条款母块和产品能力矩阵，共50条 供构建评测集使用。"""
"""
按险种分布
重疾险（产品 1 / 2 / 3）：17 条
寿险（产品 7 / 8 / 9）：14 条
医疗险（产品 4 / 6，产品 5 与 4 共用条款）：11 条
意外险（产品 10 / 12，产品 11 与 10 共用条款）：8 条


按主题分布
责任免除（exclusion）：10 条
犹豫期 / 退保（hesitation_surrender）：10 条
理赔申请 / 通知 / 时效（claim_process）：10 条
保险责任 / 赔付计算（coverage_payout）：8 条
分红 / 宽限期 / 复效（dividend_grace）：6 条
等待期（waiting_period）：4 条
续保 / 保证续保（renewal）：2 条

"""

import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import unicodedata

from sqlalchemy import select

from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database
from app.modules.premium.models import ProductPricingSchema
from app.modules.product.models import Product
from app.rag.models import ParentChunk

logger = get_logger(__name__)

OUTPUT_PATH = Path(__file__).resolve().parent / "workdir" / "candidates.json"

MIN_CONTENT_LEN = 100
MAX_CONTENT_LEN = 4000
NOISE_TITLES = (
    "阅读指引", "条款目录", "拥有的重要权益", "应当特别注意的事项",
    "附表", "释义", "其他免责", "其他责任免除", "受益人", "未成年人",
)

# 顺序按专一性从高到低排列，分值相同时优先归入更具体的主题。
TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "waiting_period": ("等待期", "观察期"),
    "exclusion": ("责任免除", "不承担保险责任", "不承担给付", "除外责任"),
    "renewal": ("保证续保", "续保", "费率调整", "停售"),
    "hesitation_surrender": ("犹豫期", "解除合同", "退保", "现金价值"),
    "dividend_grace": ("红利", "分红", "宽限期", "效力中止", "复效"),
    "claim_process": ("保险金申请", "保险金的申请", "保险事故通知", "诉讼时效", "理赔"),
    "coverage_payout": ("保险责任", "赔付比例", "免赔额", "外购药", "特需", "保险金计算", "意外身故", "意外伤残", "重大疾病"),
}


def _norm(text: str) -> str:
    """统一 PDF 解析残留的兼容汉字。"""
    return unicodedata.normalize("NFKC", text).strip()


def _is_noise(section_path: list[str], content: str) -> bool:
    if not (MIN_CONTENT_LEN <= len(content) <= MAX_CONTENT_LEN):
        return True
    title = " ".join(section_path)
    return any(noise in title for noise in NOISE_TITLES)


def _score_topics(section_path: list[str], content: str) -> dict[str, int]:
    # 只匹配最末级章节标题，避免上级大标题（如“保险责任和责任免除”）串味。
    leaf_title = section_path[-1] if section_path else ""
    scores: dict[str, int] = {}
    for topic, keywords in TOPIC_KEYWORDS.items():
        title_hits = sum(kw in leaf_title for kw in keywords)
        body_hits = sum(kw in content for kw in keywords)
        score = title_hits * 3 + body_hits
        if title_hits > 0 or body_hits >= 2:
            scores[topic] = score
    return scores


async def load_source_data() -> tuple[list[Product], set[int], list[ParentChunk]]:
    async with AsyncSessionFactory() as session:
        products = (
            await session.scalars(
                select(Product).where(Product.status == "active").order_by(Product.id.asc())
            )
        ).all()
        priced_ids = set(
            (
                await session.scalars(
                    select(ProductPricingSchema.product_id).where(
                        ProductPricingSchema.status == "active"
                    )
                )
            ).all()
        )
        chunks = (
            await session.scalars(
                select(ParentChunk).order_by(ParentChunk.product_id.asc(), ParentChunk.id.asc())
            )
        ).all()
    return list(products), priced_ids, list(chunks)


def build_payload(products: list[Product],priced_ids: set[int],chunks: list[ParentChunk],) -> dict:
    # 1. 按条款文件聚合共享关系，按产品聚合父块。
    clause_products: dict[str, list[int]] = defaultdict(list)
    for product in products:
        clause_products[product.clause_name].append(product.id)

    chunks_by_product: dict[int, list[ParentChunk]] = defaultdict(list)
    for chunk in chunks:
        chunks_by_product[chunk.product_id].append(chunk)

    # 2. 生成全部在售产品的能力矩阵（供出题与拒答题使用）。
    products_summary = [
        {
            "product_id": product.id,
            "name": product.name,
            "category": product.category,
            "insurer": product.insurer,
            "clause_name": product.clause_name,
            "min_premium": str(product.min_premium) if product.min_premium is not None else None,
            "max_premium": str(product.max_premium) if product.max_premium is not None else None,
            "target_group": product.target_group,
            "has_pricing_schema": product.id in priced_ids,
            "parent_chunk_count": len(chunks_by_product[product.id]),
            "shared_clause_product_ids": clause_products[product.clause_name],
        }
        for product in products
    ]

    # 3. 同条款文件仅以代表产品抽样一次，每个主题取高分母块，避免重复。
    candidates: list[dict] = []
    seen_clauses: set[str] = set()

    for product in products:
        if product.clause_name in seen_clauses:
            continue
        seen_clauses.add(product.clause_name)

        scored_chunks = []
        for chunk in chunks_by_product[product.id]:
            section_path = [_norm(item) for item in chunk.section_path]
            content = _norm(chunk.content)
            if _is_noise(section_path, content):
                continue
            scores = _score_topics(section_path, content)
            if scores:
                scored_chunks.append((chunk.id, section_path, content, scores))

        selected_ids = set()
        for topic in TOPIC_KEYWORDS:
            matched = [
                item for item in scored_chunks
                if topic in item[3] and item[0] not in selected_ids
            ]
            if not matched:
                continue

            # 按该主题得分降序；同分时优先正文信息更完整的块。
            chunk_id, section_path, content, scores = max(
                matched, key=lambda item: (item[3][topic], len(item[2]))
            )
            selected_ids.add(chunk_id)

            ranked_topics = sorted(scores, key=lambda name: -scores[name])
            candidates.append(
                {
                    "candidate_id": f"p{product.id}-{topic}",
                    "product_id": product.id,
                    "product_name": product.name,
                    "category": product.category,
                    "clause_name": product.clause_name,
                    "shared_clause_product_ids": clause_products[product.clause_name],
                    "primary_topic": topic,
                    "matched_topics": ranked_topics,
                    "score": scores[topic],
                    "section_path": section_path,
                    "content": content,
                    "char_count": len(content),
                }
            )

    # 4. 统计覆盖分布并检查缺口。
    by_category = Counter(item["category"] for item in candidates)
    by_topic = Counter(item["primary_topic"] for item in candidates)
    warnings = [f"主题 {topic} 未抽到候选母块" for topic in TOPIC_KEYWORDS if by_topic[topic] == 0]
    warnings.extend(
        f"产品 {product.id}（{product.name}）缺少条款父块"
        for product in products
        if not chunks_by_product[product.id]
    )

    return {
        "meta": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_products": len(products),
            "distinct_clauses": len(seen_clauses),
            "total_parent_chunks": len(chunks),
            "selected_candidates": len(candidates),
            "by_category": dict(by_category),
            "by_topic": dict(by_topic),
        },
        "products_summary": products_summary,
        "coverage_warnings": warnings,
        "candidates": candidates,
    }


async def main() -> None:
    try:
        products, priced_ids, chunks = await load_source_data()
        payload = build_payload(products, priced_ids, chunks)
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        meta = payload["meta"]
        logger.info(
            "候选母块提取完成",
            output=str(OUTPUT_PATH),
            selected=meta["selected_candidates"],
            by_category=meta["by_category"],
            by_topic=meta["by_topic"],
            warnings=payload["coverage_warnings"],
        )
    finally:
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
