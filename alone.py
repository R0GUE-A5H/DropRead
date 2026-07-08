import asyncio
import json
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from newsapi.newsapi_client import NewsApiClient

# Replace with your actual NewsAPI key
NEWSAPI_KEY = "a89d99f3fc9649b4a000da371a26d0ee"


async def fetch_news_standalone(query: str):
    """
    Runs the synchronous NewsAPI SDK inside a thread pool
    so it plays nice with async execution loops.
    """
    # 1. Initialize client
    client = NewsApiClient(api_key=NEWSAPI_KEY)

    # Calculate a fresh date window (e.g., last 3 days)
    from_date = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")

    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor() as pool:
        print(f"📡 Dispatching NewsAPI request for query: '{query}'...")

        # 2. Execute the SDK call in a worker thread
        # We use /v2/everything to get broad access to matching web articles
        response = await loop.run_in_executor(
            pool,
            lambda: client.get_everything(
                q=query,
                language="en",
                sort_by="relevancy",
                from_param=from_date,
                page_size=5,  # Keep it short for testing raw layouts
            ),
        )
    return response


async def main():
    test_query = "Intel Lunar Lake benchmarks"

    try:
        raw_data = await fetch_news_standalone(test_query)

        print("\n✅ Raw API Response Received Successfully!")
        print("=========================================")

        articles = raw_data.get("articles", [])
        if not articles:
            print("⚠️ No articles matched this specific search window.")
            return

        # 3. Transform and print out what your search node would parse
        print(f"Found {len(articles)} matching articles:\n")
        for idx, article in enumerate(articles, 1):
            source_name = article.get("source", {}).get("name", "Unknown Source")
            title = article.get("title")
            url = article.get("url")
            published_at = article.get("publishedAt")
            snippet = article.get("description", "")

            print(f"[{idx}] {title}")
            print(f"    🔗 URL: {url}")
            print(f"    🏢 Source: {source_name} | 📅 Date: {published_at}")
            print(f"    📝 Snippet: {snippet[:120]}...\n")
            print("-" * 60)

    except Exception as e:
        print(f"❌ Test failed with error: {e}")


if __name__ == "__main__":
    # Run the standalone async loop
    asyncio.run(main())
