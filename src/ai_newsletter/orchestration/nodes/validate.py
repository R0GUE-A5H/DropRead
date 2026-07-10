import json
import logging

# import os
from src.ai_newsletter.core.llm import classifier_llm
from src.ai_newsletter.orchestration.prompts import synth_prompt
from src.ai_newsletter.orchestration.states import GraphState, ValidatorAgent
from src.ai_newsletter.utils.shared import update_status

logger = logging.getLogger(__name__)


async def validation_node(state: GraphState):
    # print("-------Starting validation of crawled content------")
    # if os.getenv("FORCE_FAIL_RESUME_TEST") == "1":
    #     raise RuntimeError("Simulated failure AFTER crawl checkpoint committed")
    crawled_pages_data = state.get("state_result_page", {})
    if not crawled_pages_data:
        # print("Nothing to validate")
        await update_status(state, "running", "Nothing to validate.")
        return state
    await update_status(state, "running", "Validating content...")
    truncated_result = {
        url: page["content"][:300].replace("\n", " ").strip() + "..."
        for url, page in crawled_pages_data.items()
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
    filtered_pages_data = {
        url: data for url, data in crawled_pages_data.items() if url in kept_urls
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
        "final_search_links": validation_result.final_url,
    }
