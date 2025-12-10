import os
import httpx
import logging
from typing import Any, Dict

logger = logging.getLogger("garant-client-sync")

class GarantAPISync:
    def __init__(self, token: str, *, base_url: str = "https://api.garant.ru/v1") -> None:
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.request_timeout = float(os.getenv("GARANT_REQUEST_TIMEOUT", "30"))

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _make_safe_request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if 'timeout' not in kwargs:
            kwargs['timeout'] = self.request_timeout

        with httpx.Client() as client:
            try:
                response = client.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as e:
                logger.error(f"HTTP error: {e.response.status_code} - {e.response.text}")
                raise
            except httpx.RequestError as e:
                logger.error(f"Request failed: {e}")
                raise

    def search(self, query: str, *, count: int = 1) -> Dict[str, Any]:
        payload = {
            "text": query,
            "count": count,
            "isQuery": False,
            "kind": ["001"],
            "sort": 0,
            "sortOrder": 0,
        }
        resp = self._make_safe_request("POST", f"{self.base_url}/search", headers=self._headers(), json=payload)
        return resp.json()

    def get_document_content(self, topic_id: str) -> str:
        if not topic_id:
            return ""
        try:
            resp = self._make_safe_request("GET", f"{self.base_url}/topic/{topic_id}/text", headers=self._headers())
            return (resp.json().get("text") or "").strip()
        except Exception:
            # Попытка получить аннотацию, если полный текст недоступен
            try:
                meta_resp = self._make_safe_request("GET", f"{self.base_url}/topic/{topic_id}", headers=self._headers())
                meta = meta_resp.json()
                return meta.get('annotation') or ""
            except Exception as meta_e:
                logger.error(f"Failed to get content or metadata for topic {topic_id}: {meta_e}")
                return ""
