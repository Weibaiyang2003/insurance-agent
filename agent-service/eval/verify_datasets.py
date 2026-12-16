"""校验 eval/datasets/*.json 与本地 PostgreSQL 业务表及条款父块的一致性。"""

import asyncio
from collections import defaultdict
import json
from pathlib import Path
import sys
import unicodedata

from sqlalchemy import select

from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, close_database
from app.modules.premium.models import ProductPricingSchema
from app.modules.product.models import Product
from app.rag.models import ParentChunk

logger = get_logger(__name__)

EVAL_DIR = Path(__file__).resolve().parent
DATASETS_DIR = EVAL_DIR / "datasets"
CANDIDATES_PATH = EVAL_DIR / "workdir" / "candidates.json"

# 允许出现在意图路由数据集中的合法工作流，与 agents/schemas.py 保持一致。
VALID_INTENTS = {"chitchat", "recommendation_plan", "claim", "human_handoff", "fallback"}

# 允许出现在端到端工作流断言中的合法工具名，与顾问和理赔子图绑定工具保持一致。
VALID_TOOLS = {
    "query_candidate_products",
    "retrieve_insurance_clause",
    "get_current_insurance_plan",
    "save_insurance_plan",
    "get_product_pricing_schema",
    "calculate_premium_quote",
    "list_my_policies",
    "list_my_claims",
    "get_claim_guide",
}


def _norm(text: str) -> str:
    """做 NFKC 归一化，避免 PDF 解析残留的康熙部首等兼容字符导致误判。"""
    return unicodedata.normalize("NFKC", text).strip()


def _load_json(path: Path) -> dict:
    """按 UTF-8 读取并解析 JSON 数据集文件。"""
    return json.loads(path.read_text(encoding="utf-8"))


async def load_db_context() -> tuple[dict[int, Product], set[int], dict[int, list[tuple[str, str]]]]:
    """一次性加载在售产品、生效试算模板 ID 与按产品分组的条款父块，作为校验基准。"""
    async with AsyncSessionFactory() as session:
        # 1. 查询全部在售产品，建立 product_id -> Product 索引。
        products = {
            p.id: p
            for p in (await session.scalars(select(Product).where(Product.status == "active"))).all()
        }

        # 2. 查询已启用保费试算模板的产品 ID，用于校验“无模板防编造”拒答题前提。
        priced_ids = set(
            (
                await session.scalars(
                    select(ProductPricingSchema.product_id).where(
                        ProductPricingSchema.status == "active"
                    )
                )
            ).all()
        )

        # 3. 查询全部条款父块，归一化章节路径与正文后按产品分组，供逐字回查。
        chunks_by_product: dict[int, list[tuple[str, str]]] = defaultdict(list)
        for chunk in (await session.scalars(select(ParentChunk))).all():
            title = " > ".join(_norm(item) for item in chunk.section_path)
            chunks_by_product[chunk.product_id].append((title, _norm(chunk.content)))

    return products, priced_ids, chunks_by_product


def verify_rag_qa(
    cases: list[dict],
    products: dict[int, Product],
    priced_ids: set[int],
    chunks_by_product: dict[int, list[tuple[str, str]]],
    candidate_ids: set[str],
) -> list[str]:
    """校验 RAG 条款问答与拒答数据集的产品信息、拒答前提及原文逐字核对。"""
    errors: list[str] = []
    seen_ids: set[str] = set()

    for case in cases:
        # 1. 校验用例 ID 唯一性。
        cid = case["id"]
        if cid in seen_ids:
            errors.append(f"[rag_qa] 重复用例 ID: {cid}")
        seen_ids.add(cid)

        # 2. 校验产品存在性及名称、条款文件名与数据库严格一致。
        pid = case["product_id"]
        product = products.get(pid)
        if not product:
            errors.append(f"[rag_qa:{cid}] product_id={pid} 不存在或未上架")
            continue

        if case["product_name"] != product.name:
            errors.append(f"[rag_qa:{cid}] product_name 不一致: {case['product_name']} != {product.name}")
        if case["clause_name"] != product.clause_name:
            errors.append(f"[rag_qa:{cid}] clause_name 不一致: {case['clause_name']} != {product.clause_name}")

        # 3. 校验母块来源编号是否存在于抽样结果 candidates.json 中。
        source_cid = case.get("source_candidate_id")
        if source_cid and candidate_ids and source_cid not in candidate_ids:
            errors.append(f"[rag_qa:{cid}] source_candidate_id 不在 candidates.json 中: {source_cid}")

        # 4. 校验“无试算模板防编造”用例所选产品确实未启用在线试算模板。
        if case.get("requires_no_pricing_schema") and pid in priced_ids:
            errors.append(f"[rag_qa:{cid}] product_id={pid} 已配置试算模板，不符合无模板拒答前提")

        # 拒答题无须命中条款正文锚点，至此校验结束。
        if case["should_refuse"]:
            continue

        # 5. 非拒答题必须同时具备章节关键词和逐字原文片段。
        keywords = [_norm(kw) for kw in case.get("gold_section_keywords", [])]
        snippet = _norm(case.get("gold_quote_snippet", ""))
        if not keywords or not snippet:
            errors.append(f"[rag_qa:{cid}] 非拒答题缺少 gold_section_keywords 或 gold_quote_snippet")
            continue

        # 必须存在同一条真实父块，同时命中章节关键词与逐字原文片段，防止编造或张冠李戴。
        matched = any(
            all(kw in title for kw in keywords) and snippet in content
            for title, content in chunks_by_product.get(pid, [])
        )
        if not matched:
            errors.append(
                f"[rag_qa:{cid}] product_id={pid} 的 parent_chunks 未同时命中章节 {keywords} 与原文片段"
            )

    return errors


def verify_intent_routing(cases: list[dict]) -> list[str]:
    """校验意图路由数据集的 ID 唯一性、历史工作流及期望意图枚举是否合法。"""
    errors: list[str] = []
    seen_ids: set[str] = set()

    for case in cases:
        cid = case["id"]
        if cid in seen_ids:
            errors.append(f"[intent_routing] 重复用例 ID: {cid}")
        seen_ids.add(cid)

        # 上一轮工作流只允许为空字符串（首轮）或已注册的合法意图。
        prev = case.get("previous_workflow", "")
        if prev and prev not in VALID_INTENTS:
            errors.append(f"[intent_routing:{cid}] 非法 previous_workflow: {prev}")

        # 期望意图必须属于主图已注册的路由分支。
        if case["expected_intent"] not in VALID_INTENTS:
            errors.append(f"[intent_routing:{cid}] 非法意图: {case['expected_intent']}")

    return errors


def verify_workflow_e2e(cases: list[dict]) -> list[str]:
    """校验端到端多轮工作流数据集的 ID 唯一性，以及各轮断言工具名与意图是否合法。"""
    errors: list[str] = []
    seen_ids: set[str] = set()

    for case in cases:
        cid = case["id"]
        if cid in seen_ids:
            errors.append(f"[workflow_e2e] 重复用例 ID: {cid}")
        seen_ids.add(cid)

        # 逐轮核对期望/禁止调用的工具名及意图，避免拼写错误导致后续评测断言失效。
        for index, turn in enumerate(case.get("turns", []), start=1):
            tools_used = set(turn.get("expect_tools", [])) | set(turn.get("forbid_tools", []))
            invalid_tools = tools_used - VALID_TOOLS
            if invalid_tools:
                errors.append(f"[workflow_e2e:{cid}#turn{index}] 未知工具名: {sorted(invalid_tools)}")

            intent = turn.get("expect_intent")
            if intent and intent not in VALID_INTENTS:
                errors.append(f"[workflow_e2e:{cid}#turn{index}] 非法意图: {intent}")

    return errors


async def main() -> None:
    """串联加载数据库基准并依次校验 eval/datasets 下已存在的数据集，有错则退出。"""
    try:
        # 1. 加载数据库基准与候选母块 ID 集合。
        products, priced_ids, chunks_by_product = await load_db_context()
        candidate_ids = (
            {item["candidate_id"] for item in _load_json(CANDIDATES_PATH).get("candidates", [])}
            if CANDIDATES_PATH.is_file()
            else set()
        )

        errors: list[str] = []
        checked: dict[str, int] = {}

        # 2. 按文件是否存在依次执行对应校验，便于分阶段创建与验证数据集。
        rag_path = DATASETS_DIR / "rag_qa.json"
        if rag_path.is_file():
            cases = _load_json(rag_path)["cases"]
            checked["rag_qa.json"] = len(cases)
            errors.extend(verify_rag_qa(cases, products, priced_ids, chunks_by_product, candidate_ids))

        routing_path = DATASETS_DIR / "intent_routing.json"
        if routing_path.is_file():
            cases = _load_json(routing_path)["cases"]
            checked["intent_routing.json"] = len(cases)
            errors.extend(verify_intent_routing(cases))

        workflow_path = DATASETS_DIR / "workflow_e2e.json"
        if workflow_path.is_file():
            cases = _load_json(workflow_path)["cases"]
            checked["workflow_e2e.json"] = len(cases)
            errors.extend(verify_workflow_e2e(cases))

        # 3. 汇总结果：发现任意不一致即输出错误日志并以状态码 1 退出。
        if errors:
            for err in errors:
                logger.error(err)
            sys.exit(1)

        logger.info("数据集校验全部通过", checked=checked)
    finally:
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
