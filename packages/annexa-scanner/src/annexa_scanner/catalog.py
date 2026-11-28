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


NPM_PACKAGES: dict[str, Known] = {
    "openai": Known("openai", "llm-api"),
    "@anthropic-ai/sdk": Known("@anthropic-ai/sdk", "llm-api"),
    "@google/genai": Known("@google/genai", "llm-api"),
    "@google/generative-ai": Known("@google/generative-ai", "llm-api"),
    "@google-cloud/vertexai": Known("@google-cloud/vertexai", "llm-api"),
    "@mistralai/mistralai": Known("@mistralai/mistralai", "llm-api"),
    "cohere-ai": Known("cohere-ai", "llm-api"),
    "groq-sdk": Known("groq-sdk", "llm-api"),
    "replicate": Known("replicate", "llm-api"),
    "@aws-sdk/client-bedrock-runtime": Known("@aws-sdk/client-bedrock-runtime", "llm-api"),
    "@azure/openai": Known("@azure/openai", "llm-api"),
    "@azure-rest/ai-inference": Known("@azure-rest/ai-inference", "llm-api"),
    "ai": Known("ai", "orchestration"),
    "@ai-sdk/": Known("@ai-sdk", "orchestration"),
    "@openrouter/ai-sdk-provider": Known("@openrouter/ai-sdk-provider", "llm-gateway"),
    "langchain": Known("langchain", "orchestration"),
    "@langchain/": Known("@langchain", "orchestration"),
    "@langchain/langgraph": Known("@langchain/langgraph", "orchestration"),
    "llamaindex": Known("llamaindex", "orchestration"),
    "@mastra/core": Known("@mastra/core", "agents"),
    "@openai/agents": Known("@openai/agents", "agents"),
    "ollama": Known("ollama", "llm-runtime"),
    "@huggingface/inference": Known("@huggingface/inference", "model-hub"),
    "@huggingface/transformers": Known("@huggingface/transformers", "model-library"),
    "@xenova/transformers": Known("@xenova/transformers", "model-library"),
    "@tensorflow/tfjs": Known("@tensorflow/tfjs", "ml-framework"),
    "@tensorflow/tfjs-node": Known("@tensorflow/tfjs-node", "ml-framework"),
    "onnxruntime-node": Known("onnxruntime-node", "ml-runtime"),
    "onnxruntime-web": Known("onnxruntime-web", "ml-runtime"),
    "@mediapipe/tasks-vision": Known("@mediapipe/tasks-vision", "computer-vision"),
    "face-api.js": Known("face-api.js", "biometrics"),
    "@vladmandic/face-api": Known("@vladmandic/face-api", "biometrics"),
    "@elevenlabs/elevenlabs-js": Known("@elevenlabs/elevenlabs-js", "speech"),
    "@pinecone-database/pinecone": Known("@pinecone-database/pinecone", "vector-store"),
    "chromadb": Known("chromadb", "vector-store"),
    "@qdrant/js-client-rest": Known("@qdrant/js-client-rest", "vector-store"),
    "weaviate-client": Known("weaviate-client", "vector-store"),
}


def npm_package_name(specifier: str) -> str | None:
    if specifier.startswith((".", "/", "node:")) or not specifier:
        return None
    parts = specifier.split("/")
    if specifier.startswith("@"):
        return "/".join(parts[:2]) if len(parts) >= 2 else None
    return parts[0]


def lookup_npm(specifier: str) -> Known | None:
    package = npm_package_name(specifier)
    if package is None:
        return None
    exact = NPM_PACKAGES.get(package)
    if exact is not None:
        return exact
    scope = package.split("/")[0] + "/"
    family = NPM_PACKAGES.get(scope)
    if family is not None:
        return Known(package, family.category)
    return None


def lookup(module: str) -> Known | None:
    parts = module.split(".")
    for size in range(len(parts), 0, -1):
        found = MODULES.get(".".join(parts[:size]))
        if found is not None:
            return found
    return None
