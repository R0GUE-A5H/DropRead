async def run_saved(pipeline, data, config):
    snapshot = await pipeline.aget_state(config)
    if snapshot.values:
        # The gatekeeper may rephrase an identical request after restart.
        # Legacy checkpoints only recorded the canonical title.
        field = "plain_topic" if snapshot.values.get("plain_topic") else "topic"
        if any(snapshot.values.get(k) != data.get(k) for k in (field, "digest_id")):
            raise ValueError("Checkpoint identity mismatch")
        if not snapshot.next:
            if (
                snapshot.values.get("final_search_links") == []
                or snapshot.values.get("synthesis_summary") == "LOW_SIGNAL_ERROR"
            ):
                return await pipeline.ainvoke(data, config=config)
            return snapshot.values
        return await pipeline.ainvoke(None, config=config)
    return await pipeline.ainvoke(data, config=config)
