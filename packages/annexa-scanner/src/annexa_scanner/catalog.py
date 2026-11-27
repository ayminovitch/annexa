from dataclasses import dataclass


@dataclass(frozen=True)
class Known:
    package: str
    category: str


MODULES: dict[str, Known] = {
    "openai": Known("openai", "llm-api"),
    "anthropic": Known("anthropic", "llm-api"),
    "mistralai": Known("mistralai", "llm-api"),
    "cohere": Known("cohere", "llm-api"),
    "groq": Known("groq", "llm-api"),
    "together": Known("together", "llm-api"),
    "replicate": Known("replicate", "llm-api"),
    "litellm": Known("litellm", "llm-gateway"),
    "ollama": Known("ollama", "llm-runtime"),
    "vllm": Known("vllm", "llm-runtime"),
    "llama_cpp": Known("llama-cpp-python", "llm-runtime"),
    "google.genai": Known("google-genai", "llm-api"),
    "google.generativeai": Known("google-generativeai", "llm-api"),
    "vertexai": Known("google-cloud-aiplatform", "llm-api"),
    "google.cloud.aiplatform": Known("google-cloud-aiplatform", "llm-api"),
    "boto3": Known("boto3", "cloud-sdk"),
    "azure.ai.inference": Known("azure-ai-inference", "llm-api"),
    "azure.ai.openai": Known("azure-ai-openai", "llm-api"),
    "langchain": Known("langchain", "orchestration"),
    "langchain_core": Known("langchain-core", "orchestration"),
    "langchain_openai": Known("langchain-openai", "orchestration"),
    "langchain_anthropic": Known("langchain-anthropic", "orchestration"),
    "langchain_community": Known("langchain-community", "orchestration"),
    "langgraph": Known("langgraph", "orchestration"),
    "llama_index": Known("llama-index", "orchestration"),
    "haystack": Known("haystack-ai", "orchestration"),
    "crewai": Known("crewai", "agents"),
    "autogen": Known("autogen-agentchat", "agents"),
    "autogen_agentchat": Known("autogen-agentchat", "agents"),
    "pydantic_ai": Known("pydantic-ai", "agents"),
    "dspy": Known("dspy", "orchestration"),
    "semantic_kernel": Known("semantic-kernel", "orchestration"),
    "instructor": Known("instructor", "orchestration"),
    "transformers": Known("transformers", "model-library"),
    "sentence_transformers": Known("sentence-transformers", "model-library"),
    "diffusers": Known("diffusers", "model-library"),
    "huggingface_hub": Known("huggingface-hub", "model-hub"),
    "torch": Known("torch", "ml-framework"),
    "tensorflow": Known("tensorflow", "ml-framework"),
    "keras": Known("keras", "ml-framework"),
    "jax": Known("jax", "ml-framework"),
    "sklearn": Known("scikit-learn", "ml-framework"),
    "xgboost": Known("xgboost", "ml-framework"),
    "lightgbm": Known("lightgbm", "ml-framework"),
    "catboost": Known("catboost", "ml-framework"),
    "onnxruntime": Known("onnxruntime", "ml-runtime"),
    "spacy": Known("spacy", "nlp"),
    "ultralytics": Known("ultralytics", "computer-vision"),
    "face_recognition": Known("face-recognition", "biometrics"),
    "deepface": Known("deepface", "biometrics"),
    "insightface": Known("insightface", "biometrics"),
    "mediapipe": Known("mediapipe", "computer-vision"),
    "whisper": Known("openai-whisper", "speech"),
    "elevenlabs": Known("elevenlabs", "speech"),
    "chromadb": Known("chromadb", "vector-store"),
    "pinecone": Known("pinecone", "vector-store"),
    "qdrant_client": Known("qdrant-client", "vector-store"),
    "weaviate": Known("weaviate-client", "vector-store"),
    "pgvector": Known("pgvector", "vector-store"),
}


def lookup(module: str) -> Known | None:
    parts = module.split(".")
    for size in range(len(parts), 0, -1):
        found = MODULES.get(".".join(parts[:size]))
        if found is not None:
            return found
    return None
