import asyncio
from backend.extensions import parallel_web_search, browser_action
async def main():
    print("Testing parallel_web_search...")
    res = await parallel_web_search(["playwright python", "fastapi github"])
    print(f"Search results keys: {res.keys()}")
    print(f"Number of search results: {len(res.get('search_results', []))}")
    print(f"Number of read pages: {len(res.get('read_pages', {}))}")
    print("\nTesting browser_action...")
    res = browser_action(action="goto", url="https://example.com")
    print(f"Browser action result keys: {res.keys()}")
    if "content" in res:
        print(f"Content length: {len(res['content'])}")
        print(f"Title: {res.get('title')}")
if __name__ == "__main__":
    asyncio.run(main())