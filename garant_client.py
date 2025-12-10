import os
import re
import time
import logging
from typing import Any, Dict

import httpx

# Deprecated: query improvement handled by Example/openai_client.OpenAIClient

logger = logging.getLogger("garant-client")


class GarantAPI:
    def __init__(self, token: str | None = None, *, base_url: str = "https://api.garant.ru/v1") -> None:
        self.token = token or os.getenv("GARANT_API_TOKEN", "")
        self.base_url = base_url.rstrip("/")
        self.request_timeout = float(os.getenv("GARANT_REQUEST_TIMEOUT", "30"))
        self.max_documents = int(os.getenv("GARANT_MAX_DOCUMENTS", "1"))

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _preprocess_query(self, query: str) -> str:
        try:
            # Use GPT to improve the query if it's long enough
            # Disabled external query improvement to avoid duplicate OpenAI usage

            # Fallback to basic keyword extraction
            q = (query or "").lower()
            q = re.sub(r"[^\w\s]", " ", q)
            stop_words = {
                'что','как','какие','где','когда','почему','зачем','кто','чем','при','для','про','об','в','на','под','над','из','от','у','и','или','да','нет','не','ли','бы','же','за','без','до','по','со','через','около','можно','нужно','надо','если','то','этот','эта','это','эти','тот','та','те','такой','такая','такое','такие','свой','своя','свое','свои','наш','ваш','который','которая','которое','которые','куда','откуда','какой','чей','чья','чье','чьи'
            }
            words = [w for w in q.split() if len(w) > 2 and w not in stop_words]
            if not words:
                return query

            words.sort(key=len, reverse=True)
            return " ".join(words[:3])
        except Exception as e:
            logger.error(f"Error in query preprocessing: {e}")
            return query

    async def _make_safe_request(self, method: str, url: str, **kwargs) -> httpx.Response:
        max_retries = 3
        retry_delay = 2

        if 'timeout' not in kwargs:
            kwargs['timeout'] = self.request_timeout

        async with httpx.AsyncClient() as client:
            for attempt in range(max_retries):
                try:
                    response = await client.request(method, url, **kwargs)
                    if response.status_code == 423: # Locked
                        logger.warning(f"Resource temporarily locked (423): {url}")
                        return response
                    if response.status_code >= 500: # Server error
                        if attempt < max_retries - 1:
                            logger.warning(f"Server error {response.status_code}, retrying in {retry_delay}s...")
                            await asyncio.sleep(retry_delay)
                            retry_delay *= 2
                            continue
                    return response
                except (httpx.ConnectError, httpx.TimeoutException) as e:
                    if attempt < max_retries - 1:
                        logger.warning(f"Request failed ({e}), retrying in {retry_delay}s...")
                        await asyncio.sleep(retry_delay)
                        retry_delay *= 2
                        continue
                    raise
        raise Exception(f"Max retries exceeded for {url}")

    async def search(self, query: str, *, count: int | None = None) -> Dict[str, Any]:
        if not self.token:
            logger.info("GARANT: missing token")
            return {"documents": [], "error": "No GARANT_API_TOKEN"}

        processed_query = self._preprocess_query(query)
        limit = self.max_documents if count is None else max(1, min(count, self.max_documents))
        payload = {
            "text": processed_query,
            "count": limit,
            "isQuery": False,
            "kind": ["001"], # Federal legislation
            "sort": 0, # by relevance
            "sortOrder": 0,
        }

        try:
            logger.info("Sending GARANT request: POST /search with payload: %s", payload)
            resp = await self._make_safe_request("POST", f"{self.base_url}/search", headers=self._headers(), json=payload)
            logger.info("GARANT response status: %s", resp.status_code)

            if resp.status_code == 423:
                return {"documents": [], "error": "temporarily_locked"}
            resp.raise_for_status()

            data = resp.json()
            raw_docs = (data.get("documents") or [])[:limit]
            logger.info("GARANT found documents: %s", len(raw_docs))

            documents = []
            for d in raw_docs:
                doc_content = await self._get_document_content(d.get('topic'), d.get('name'))
                documents.append({
                    'title': d.get('name', ''),
                    'document_id': d.get('topic', ''),
                    'url': f"https://internet.garant.ru{d.get('url', '')}",
                    'section': '',
                    'subsection': '',
                    'relevant_text': doc_content if doc_content else 'Документ временно недоступен',
                })
            return {"documents": documents, "total_count": len(documents)}

        except Exception as e:
            logger.exception("GARANT request_failed: %s", e)
            return {"documents": [], "error": "request_failed"}

    async def _get_document_content(self, topic_id: str, doc_title: str = "") -> str:
        if not topic_id:
            return ""
        try:
            # Try to get full text first
            resp = await self._make_safe_request("GET", f"{self.base_url}/topic/{topic_id}/text", headers=self._headers())
            if resp.status_code == 200:
                return (resp.json().get("text") or "").strip()

            # If locked or failed, try to get metadata
            if resp.status_code == 423:
                logger.warning(f"Document {topic_id} is locked, trying to get metadata.")

            meta_resp = await self._make_safe_request("GET", f"{self.base_url}/topic/{topic_id}", headers=self._headers())
            if meta_resp.status_code == 200:
                meta = meta_resp.json()
                # FINAL FIX: Return ONLY the annotation as a fallback, no number, no title.
                return meta.get('annotation') or ""

            return "Не удалось получить информацию о документе."
        except Exception as e:
            logger.error(f"Failed to get content for topic {topic_id}: {e}")
            return ""
