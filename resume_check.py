"""Two separate Python processes share only the disposable PostgreSQL checkpoint."""

import asyncio
import os
import sys

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg.conninfo import make_conninfo

from briefing.jobs import guard
from src.ai_newsletter.orchestration.resume import run_saved


async def check(phase):
    guard(os.environ)
    if os.environ["POSTGRES_DB"] != "dropread_test":
        raise RuntimeError("Test database required")
    dsn = make_conninfo(
        host="127.0.0.1",
        port=55432,
        user="dropread_test",
        dbname="dropread_test",
        password=os.environ["POSTGRES_PASSWORD"],
    )
    calls = []

    def search(state):
        calls.append("search")
        return {**state, "sources": ["S01"]}

    def synth(state):
        calls.append("synth")
        if phase == "stop":
            raise InterruptedError("synthetic interruption")
        return {**state, "result": state["sources"][0]}

    graph = StateGraph(dict)
    graph.add_node("search", search)
    graph.add_node("synth", synth)
    graph.add_edge(START, "search")
    graph.add_edge("search", "synth")
    graph.add_edge("synth", END)
    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
        await saver.setup()
        pipe = graph.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": "fixture-1"}}
        data = {"topic": "Python", "digest_id": "fixture-1"}
        try:
            result = await run_saved(pipe, data, config)
        except InterruptedError:
            assert phase == "stop" and calls == ["search", "synth"]
        else:
            assert (
                phase == "resume" and result["result"] == "S01" and calls == ["synth"]
            )
            assert (await run_saved(pipe, data, config)) == result and calls == [
                "synth"
            ]
        print("PASS", phase, calls)


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(check(sys.argv[1]))
