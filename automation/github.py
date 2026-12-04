"""GitHub interfaces used by the trusted workflow jobs."""

import json
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class GitHubError(RuntimeError):
    def __init__(self, status, method, path):
        self.status = status
        super().__init__(f"GitHub returned {status} for {method} {path}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


class GitHub:
    def __init__(self, repository, token):
        self.repository = repository
        self.base = f"/repos/{repository}"
        self.token = token
        self.opener = build_opener(NoRedirect())

    def request(self, url, *, method="GET", json_body=None, binary=None, accept="application/vnd.github+json"):
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if json_body is not None:
            binary = json.dumps(json_body, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
        elif binary is not None:
            headers["Content-Type"] = "application/zip"
        response = self.opener.open(Request(url, data=binary, headers=headers, method=method), timeout=30)
        with response:
            data = response.read(12 * 1024 * 1024 + 1)
        if len(data) > 12 * 1024 * 1024:
            raise ValueError("Response exceeds the pilot size limit")
        return data

    def api(self, path, *, method="GET", data=None, missing=False):
        try:
            body = self.request(f"https://api.github.com{path}", method=method, json_body=data)
        except HTTPError as error:
            if missing and error.code == 404:
                return None
            raise GitHubError(error.code, method, path.split("?")[0]) from None
        return json.loads(body) if body else None

    def repo(self, path, **kwargs):
        return self.api(self.base + path, **kwargs)

    def pages(self, path):
        separator = "&" if "?" in path else "?"
        for page in range(1, 51):
            batch = self.repo(f"{path}{separator}per_page=100&page={page}")
            yield from batch
            if len(batch) < 100:
                return
        raise ValueError("Too many GitHub results for the pilot")

    def graphql(self, query, **variables):
        response = self.api("/graphql", method="POST", data={"query": query, "variables": variables})
        if response.get("errors"):
            raise RuntimeError("Projects GraphQL request failed; check project fields and App permissions")
        return response["data"]

    def download(self, path):
        try:
            return self.request(f"https://api.github.com{self.base}{path}", accept="application/octet-stream")
        except HTTPError as error:
            if error.code not in (301, 302, 303, 307, 308):
                raise GitHubError(error.code, "GET", path) from None
            location = error.headers.get("Location", "")
        if urlsplit(location).scheme != "https":
            raise ValueError("GitHub did not return an HTTPS download URL")
        # Signed storage URLs must never receive a GitHub App token.
        return GitHub(self.repository, "").request(location, accept="application/octet-stream")

    def upload_release_asset(self, template_url, name, content):
        endpoint = template_url.split("{", 1)[0]
        if not endpoint.startswith(f"https://uploads.github.com{self.base}/releases/"):
            raise ValueError("Unexpected GitHub Release asset upload URL")
        try:
            result = self.request(endpoint + "?" + urlencode({"name": name}), method="POST", binary=content)
        except HTTPError as error:
            raise GitHubError(error.code, "POST", "/releases/assets") from None
        return json.loads(result)

    def ref(self, kind, value):
        return self.repo(f"/git/ref/{kind}/{quote(value, safe='/')}", missing=True)
