"""GitHub access: per-job App installation tokens (never stored) or a self-host PAT."""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from app.config import Settings


class GitHubError(Exception):
    pass


@dataclass
class GitHubClient:
    settings: Settings

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.github_token
            or (
                self.settings.github_app_id
                and (
                    self.settings.github_app_private_key
                    or self.settings.github_app_private_key_path
                )
            )
        )

    def _app_jwt(self) -> str:
        import jwt  # optional dependency: `uv sync --extra github-app`

        key = self.settings.github_app_key
        assert key is not None
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self.settings.github_app_id}
        return jwt.encode(payload, key, algorithm="RS256")

    def token_for(self, full_name: str) -> str | None:
        """Mint a short-lived installation token for one repo (or fall back to the PAT)."""
        if self.settings.github_app_id and self.settings.github_app_key:
            headers = {
                "Authorization": f"Bearer {self._app_jwt()}",
                "Accept": "application/vnd.github+json",
            }
            with httpx.Client(base_url=self.settings.github_api_url, timeout=20) as http:
                inst = http.get(f"/repos/{full_name}/installation", headers=headers)
                if inst.status_code == 404:
                    return None  # App not installed on this repo
                inst.raise_for_status()
                token = http.post(
                    f"/app/installations/{inst.json()['id']}/access_tokens",
                    headers=headers,
                    json={"repositories": [full_name.split("/", 1)[1]]},
                )
                token.raise_for_status()
                return token.json()["token"]
        if self.settings.github_token:
            return self.settings.github_token.get_secret_value()
        return None

    def open_pull_request(
        self,
        token: str,
        full_name: str,
        *,
        head: str,
        base: str,
        title: str,
        body: str,
        draft: bool,
    ) -> str:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        with httpx.Client(base_url=self.settings.github_api_url, timeout=30) as http:
            resp = http.post(
                f"/repos/{full_name}/pulls",
                headers=headers,
                json={
                    "title": title,
                    "head": head,
                    "base": base,
                    "body": body,
                    "draft": draft,
                    "maintainer_can_modify": True,
                },
            )
            if resp.status_code >= 400:
                raise GitHubError(
                    f"GitHub refused the pull request ({resp.status_code}): "
                    f"{resp.json().get('message', '')}"
                )
            return resp.json()["html_url"]

    def comment(self, token: str, full_name: str, number: int, body: str) -> None:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        with httpx.Client(base_url=self.settings.github_api_url, timeout=20) as http:
            resp = http.post(
                f"/repos/{full_name}/issues/{number}/comments", headers=headers, json={"body": body}
            )
            if resp.status_code >= 400:
                raise GitHubError(f"GitHub refused the comment ({resp.status_code})")
