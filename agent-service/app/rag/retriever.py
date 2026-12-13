from langchain_milvus import Milvus
from pymilvus import Function, FunctionType
from langchain_core.documents import Document 
from app.infra.database import AsyncSessionFactory
from .repository import ParentChunkRepository
import httpx
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# 精排模型reranker
async def rerank_documents(query:str,documents:list[Document],k:int=5,client:httpx.AsyncClient|None =None)->list[Document]:
    if  not documents:
        return []
    # 1. 准备精排请求，保留原召回顺序作为兜底。
    top_n = min(k,len(documents))
    fallback = documents[:top_n]  # 从原来的RRF顺序中截取前top-k条

    url = f"{settings.rag.reranker_base_url.rstrip('/')}/rerank"
    header = {"Authorization":f"Bearer {settings.rag.reranker_api_key.get_secret_value()}"}
    body = {
            "model":settings.rag.reranker_model,
            "query":query,
            "documents":[doc.page_content for doc in documents],
            "top_n":top_n,
            "return_documents":False
            }                 

    try:
        # 2. 在线检索复用客户端，独立脚本使用临时客户端。
        if not client:
            async with httpx.AsyncClient(timeout=30) as temporary_client:
                response = await temporary_client.post(url, headers=header, json=body)
        
        else:
            response = await client.post(url, headers=header, json=body)

        response.raise_for_status()
        results = response.json().get("results")
        if not results:
            return fallback
        
        # 3. 按精排索引取回原始 Document，保留 parent_id 等信息。
        ranked = []
        for result in results[:top_n]:
            index = result["index"]
            if type(index) is not int or not 0 <= index < len(documents):
                raise ValueError("精排接口返回的文档索引无效")

            # 取回原始 Document，保留 parent_id 等 metadata。
            ranked.append(documents[index])

        return ranked
    except (httpx.HTTPError,ValueError):
        logger.exception(
            "精排模型出错，降级到RRF",
            model = settings.rag.reranker_model,
            candidate_cnt = len(documents),
            final_k = top_n
        )
        return fallback
    
class ParentChunkRetriever:

    def __init__(self, vector_store: Milvus,http_client: httpx.AsyncClient | None = None,):
        self._vector_store = vector_store
        self._http_client = http_client


    # 1. 双路召回，RRF 融合后保留 candidate_k 条。
    async def retrieve(self, query: str, product_id: int, k: int=5):
        final_k = k     # 精排最后的数量
        candidate_k = max(final_k * 2 ,10)  #RRF融合后的数量 
        # 1.1.混合检索，召回子块 list[Document]
        child_chunks = await self._vector_store.asimilarity_search(
            query,
            k=candidate_k,  # 返回得分最高的K条
            fetch_k=max(15,candidate_k),  # 初筛时返回的文档的数量
            expr=f"product_id == {product_id}",
            reranker=Function(
                name="rrf_fusion",
                input_field_names=[],
                function_type=FunctionType.RERANK,
                params={"reranker": "rrf", "k": 60},
            ),
        )
        # child_chunks 此时是 Milvus 返回的 RRF 候选。
        candidates = child_chunks

        # 2. 精排前过滤，避免无效子块占用精排名额。
        valid_candidates = [
            doc for doc in candidates
            if doc.metadata.get("parent_id")
        ]

        if len(valid_candidates) != len(candidates):
            logger.warning(
                "候选中有无效的父块ID",
                product_id=product_id,
                dropped_count=len(candidates) - len(valid_candidates),
            )

        # 没有有效候选时，跳过精排接口和数据库查询。
        if not valid_candidates:
            return []
        
        # 3. 调用精排模型，选出前 k 个子块。
        child_chunks = await rerank_documents(query, valid_candidates, final_k,client=self._http_client)
        # 4. 从子块中拿到parent_id，并且去重
        parent_ids = list(
            dict.fromkeys(  # 用字典的键将列表去重，最后再转化为列表 
                child.metadata.get("parent_id") for child in child_chunks
            )
        )
        if not parent_ids:
            return []

        # 5.查询父块
        async with AsyncSessionFactory() as session:
            repo = ParentChunkRepository(session)
            parents = await repo.query_by_ids(parent_ids)


        # 6.把parents按照检索回来的顺序排序

        # 6.1.把parents变成一个字典，key是parent_id，值是parent
        # uuid----》str
        parent_id_dict = {
            str(parent.id): parent
            for parent in parents
        }

        # 6.2.遍历parent_ids，逐一找到parent，放到列表中====》从而相当于按照重排序模型检索回来的进行排序
        parent_chunks = [
            parent_id_dict.get(id)
            for id in parent_ids
            if id in parent_id_dict
        ]

        return parent_chunks

"""
用户问题 + product_id 过滤(比如说不同的产品可能会有相同的条款解释--比如条款a的等待期和条款b的等待期是不同的)
    ├─ 向量语义召回：Ollama Embedding → Milvus dense（15个）
    └─ 关键词召回：BM25 → Milvus sparse（15个）
                    ↓
                RRF 排名融合（10个）
                    ↓
        调用 Qwen3-Reranker-4B 精排
                    ↓
             选取前 k 个子块（5个）
                    ↓
          parent_id 去重 → PostgreSQL 查询父块
                    ↓
        完整条款返回 Agent → 模型生成流式回答

"""

