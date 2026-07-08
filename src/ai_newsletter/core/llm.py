from langchain_groq import ChatGroq

from src.ai_newsletter.core.config import get_settings

settings = get_settings()

llm = ChatGroq(model=settings.groq_model, api_key=settings.groq_api_key)
classifier_llm = ChatGroq(
    model=settings.groq_model_fast, api_key=settings.groq_api_key, temperature=0
)
