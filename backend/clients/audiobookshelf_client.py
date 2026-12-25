"""Audiobookshelf client: reads the API key owner's listening sessions, nothing else."""

import requests

PAGE_SIZE = 100
MAX_PAGES = 50


class AudiobookshelfClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 30):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def get_listening_sessions(self, all_pages: bool = False) -> list[dict]:
        """Return listening sessions, newest first: the latest page, or the whole history."""
        sessions: list[dict] = []
        with requests.Session() as client:
            client.headers["Authorization"] = f"Bearer {self.api_key}"
            for page in range(MAX_PAGES if all_pages else 1):
                response = client.get(
                    f"{self.base_url}/api/me/listening-sessions",
                    params={"itemsPerPage": PAGE_SIZE, "page": page},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                data = response.json()
                sessions.extend(data.get("sessions") or [])
                if page + 1 >= (data.get("numPages") or 0):
                    break
        return sessions
