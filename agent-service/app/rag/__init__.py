"""
这个代码的作用就是其它模块加载rag模块时，就会自动进行初始化embeddings，pipeline，retriever
"""



from langchain_ollama import OllamaEmbeddings
from langchain_community.embeddings import DashScopeEmbeddings
from langchain_milvus import Milvus, BM25BuiltInFunction
from app.core.config import settings
from app.core.logging import get_logger
from app.rag.pipeline import RAGPipeline
from app.rag.retriever import ParentChunkRetriever
logger = get_logger(__name__)
# 1.初始化向量模型
embeddings = OllamaEmbeddings(
    model=settings.rag.embedding_model,
    dimensions=settings.rag.embedding_dimensions,
    base_url=settings.rag.ollama_base_url,
)
# embeddings = DashScopeEmbeddings(
#     model=settings.rag.embedding_model,
#     # base_url = settings.rag.dashscope_base_url,
#     dashscope_api_key=settings.rag.dashscope_api_key
# )



# 2、初始化 VectorStore，会自动创建Collection
vector_store = Milvus(
    embedding_function=embeddings,
    collection_name=settings.rag.milvus_collection,
    builtin_function=BM25BuiltInFunction(analyzer_params={"type": "chinese"}),
    vector_field=["dense", "sparse"],
    connection_args={"uri": settings.rag.milvus_url},
    auto_id=True,
)

# 3.创建Pipeline
rag_pipeline = RAGPipeline(vector_store)

# 4.创建Retriever
retriever = ParentChunkRetriever(vector_store)


# 5.关闭资源
def close_rag():
    logger.info("RAG系统关闭中...")
    rag_pipeline.close()
    vector_store.client.close()

# 控制室from app.rag import * 
__all__ = ['rag_pipeline', 'retriever', 'close_rag']
