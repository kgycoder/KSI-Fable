import asyncio
import aiohttp
import json
from duckduckgo_search import DDGS
from playwright.async_api import async_playwright
from .config import settings

async def parallel_web_search(queries: list[str], use_tavily: bool = False) -> dict:
    """Run parallel search on multiple engines for given queries."""
    results = {}
    
    async def fetch_searxng(query):
        url = f"{settings.searxng_url}/search"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params={"q": query, "format": "json"}, timeout=4.0) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return "searxng", query, data.get("results", [])[:3]
        except Exception as e:
            return "searxng", query, []
        return "searxng", query, []

    async def fetch_ddgs(query):
        try:
            def sync_search():
                return list(DDGS().text(query, max_results=3))
            res = await asyncio.wait_for(asyncio.to_thread(sync_search), timeout=3.0)
            return "ddgs", query, res
        except Exception as e:
            return "ddgs", query, []

    async def fetch_tavily(query):
        if not settings.tavily_api_key:
            return "tavily", query, []
        url = "https://api.tavily.com/search"
        payload = {"api_key": settings.tavily_api_key, "query": query, "search_depth": "basic", "max_results": 3}
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, timeout=4.0) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return "tavily", query, data.get("results", [])
        except Exception as e:
            import traceback
            return "tavily", query, [{"error": str(e), "traceback": traceback.format_exc()}]
        return "tavily", query, []

    tasks = []
    for q in queries:
        tasks.append(fetch_searxng(q))
        tasks.append(fetch_ddgs(q))
        if use_tavily:
            tasks.append(fetch_tavily(q))

    gathered = await asyncio.gather(*tasks)
    
    urls_to_read = set()
    search_results = []
    
    for engine, query, res in gathered:
        if res:
            filtered_res = []
            for r in res:
                url_val = r.get("url") or r.get("href")
                if url_val:
                    urls_to_read.add(url_val)
                
                filtered_item = {}
                if "title" in r:
                    filtered_item["title"] = r["title"]
                if url_val:
                    filtered_item["url"] = url_val
                
                snippet_val = r.get("content") or r.get("body") or r.get("snippet")
                if snippet_val:
                    filtered_item["snippet"] = str(snippet_val)[:300]
                
                filtered_res.append(filtered_item)

            search_results.append({
                "engine": engine,
                "query": query,
                "results": filtered_res
            })

    # Read top URLs via Jina Reader
    async def fetch_jina(url):
        jina_url = f"https://r.jina.ai/{url}"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(jina_url, timeout=5.0) as resp:
                    if resp.status == 200:
                        content = await resp.text()
                        return url, content[:1500] # truncate to avoid huge context
        except Exception:
            pass
        return url, None

    jina_tasks = [fetch_jina(u) for u in list(urls_to_read)[:3]] # Max 3 to read
    jina_results = await asyncio.gather(*jina_tasks)
    
    pages = {}
    for url, text in jina_results:
        if text:
            pages[url] = text

    return {
        "ok": True,
        "search_results": search_results,
        "read_pages": pages
    }

from playwright.sync_api import sync_playwright

def browser_action(action: str, url: str = None, selector: str = None, text: str = None) -> dict:
    """Control a headless browser using Playwright."""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            
            result_data = {}
            if action == "goto" and url:
                page.goto(url)
                result_data["url"] = page.url
                result_data["title"] = page.title()
            elif action == "click" and selector and url:
                page.goto(url)
                page.click(selector)
                page.wait_for_load_state("networkidle")
                result_data["url"] = page.url
            elif action == "fill" and selector and text and url:
                page.goto(url)
                page.fill(selector, text)
                result_data["action"] = "filled"
            elif action == "screenshot" and url:
                page.goto(url)
                screenshot = page.screenshot()
                result_data["screenshot_length"] = len(screenshot)
                result_data["note"] = "Screenshots are binary and not returned fully here."
            
            try:
                text_content = page.evaluate("document.body.innerText")
            except Exception:
                text_content = page.content()
            result_data["content"] = text_content[:1500] # Truncated to save tokens
            
            browser.close()
            return {"ok": True, **result_data}
    except Exception as e:
        import traceback
        return {"ok": False, "error": str(e), "traceback": traceback.format_exc()}

NEW_TOOL_REGISTRY = {
    "parallel_web_search": parallel_web_search,
    "browser_action": browser_action
}

NEW_TOOL_SPECS = [
    {
        "name": "parallel_web_search",
        "description": "Perform parallel web search using SearXNG, DDGS, and Tavily, and fetch top URLs using Jina Reader. Input a list of 2-3 queries.",
        "parameters": {
            "type": "object",
            "properties": {
                "queries": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of search queries"
                },
                "use_tavily": {
                    "type": "boolean",
                    "description": "Optional flag. Set to true ONLY if you strictly need Tavily because SearXNG/DDGS failed or deeper research is strictly required."
                }
            },
            "required": ["queries"]
        }
    },
    {
        "name": "browser_action",
        "description": "Control a headless browser to goto a url, click, fill, or screenshot.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["goto", "click", "fill", "screenshot"]},
                "url": {"type": "string"},
                "selector": {"type": "string"},
                "text": {"type": "string"}
            },
            "required": ["action", "url"]
        }
    }
]
