from typing import Literal, TypedDict

from pydantic import BaseModel, Field


class SearchQuery(BaseModel):
    topic: str = Field(
        "A SINGLE-LINE combined advanced search query. No newlines. No lists. No explanations."
    )


class ValidatorAgent(BaseModel):
    final_url: list[str] = Field(
        description="List of relevant article IDs to KEEP, per the quality/relevance rules. Return an empty list if none qualify.",
        default=[],
    )


class TopicAssessment(BaseModel):
    security_risk_level: Literal["safe", "prompt_injection", "unsafe_content"] = Field(
        description="Set to 'safe' ONLY if the request is structurally secure."
    )
    is_valid: bool = Field(
        description="True ONLY if the query represents a real, public, trackable macro trend."
    )
    rejection_reason: Literal[
        "none",
        "gibberish_or_incomplete",
        "fictional_premise",
        "unsafe_content",
        "self_referential_loop",
        "private_or_classified_data",
        "static_factual_lookup",
        "transactional_or_local_shop",
        "tool_or_chatbot_request",
    ] = Field(
        description="Failure class. If is_valid is True, this field MUST be exactly 'none'."
    )
    ui_error_message: str | None = Field(
        default="",
        description="Polite text explanation displayed directly to the end-user on failure.",
    )
    canonical_title: str | None = Field(
        default="",
        description="The absolute standard standard title. Empty string if invalid.",
    )
    pipeline_mode: Literal["news_roundup", "deep_dive"] = Field(
        description="news_roundup for high weekly velocity. deep_dive for slow-moving research."
    )
    optimized_search_queries: list[str] = Field(
        description="Array of EXACTLY 2 distinct programmatic search queries. Empty if invalid."
    )
    final_cache_slug: str = Field(
        description="Lowercase, underscore-separated unique string. Empty if invalid."
    )


class GraphState(TypedDict):
    plain_topic: str
    publication_dates: dict[str, str]
    topic: str
    generated_query: str
    fallback_query: str
    search_links: list[str]
    state_result_page: dict
    final_search_links: list[str]
    synthesis_summary: str
    evidence_lines: list[str]
    digest_id: str
    search_snippets: dict[str, str]
    assessment: TopicAssessment
    pipeline_mode: Literal["news_roundup", "deep_dive"]
    rejection_reason: str
    final_cache_slug: str
    canonical_title: str
