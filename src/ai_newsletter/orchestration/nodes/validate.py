import json
import logging

from src.ai_newsletter.core.llm import classifier_llm
from src.ai_newsletter.orchestration.prompts import synth_prompt
from src.ai_newsletter.orchestration.states import GraphState, ValidatorAgent
from src.ai_newsletter.utils.shared import update_status

logger = logging.getLogger(__name__)


async def validation_node(state: GraphState):
    crawled_pages_data = state.get("state_result_page", {})
    if not crawled_pages_data:
        await update_status(state, "running", "Nothing to validate.")
        return state
    await update_status(state, "running", "Validating content...")
    ids = {f"P{i}": url for i, url in enumerate(crawled_pages_data, 1)}

    def excerpt(page):
        text = page["content"]
        paragraphs = text.splitlines()
        terms = set(state["topic"].casefold().split())
        best = max(
            paragraphs,
            key=lambda p: len(terms.intersection(p.casefold().split())),
            default="",
        )
        return text[:440] + " " + (best[:320] if best not in text[:440] else "")

    truncated_result = {
        key: {"title": (page.get("title") or "")[:180], "text": excerpt(page)}
        for key, url in ids.items()
        for page in [crawled_pages_data[url]]
    }

    structured_validator = classifier_llm.with_structured_output(
        ValidatorAgent, method="json_mode"
    )

    validation_result = await structured_validator.ainvoke(
        synth_prompt.format(
            canonical_title=state["topic"],
            pipeline_mode=state.get("pipeline_mode", "news_roundup"),
            page_content=json.dumps(truncated_result, indent=2),
        )
    )
    # print(f"Validation Result: {validation_result.final_url}")
    kept_urls = validation_result.final_url if validation_result else []
    selected = {ids[k] for k in kept_urls if k in ids}
    filtered_pages_data = {
        url: data for url, data in crawled_pages_data.items() if url in selected
    }
    if not filtered_pages_data:
        logger.warning(
            "All crawled pages were filtered out by the validator due to low signal."
        )
        return {
            "final_search_links": [],
            "state_result_page": {},
        }

    return {
        "final_search_links": list(filtered_pages_data),
    }
