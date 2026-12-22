"""Infisical Cloud EU Universal Auth and project-scoped secret access."""
from http.client import HTTPSConnection
import json
from urllib.parse import urlencode

HOST = "eu.infisical.com"
KEYS = ("SERVER4_DB_HOST", "SERVER4_DB_PORT", "SERVER4_DB_NAME",
        "SERVER4_DB_USER", "SERVER4_DB_PASSWORD", "SERVER4_JWT_SECRET")


def request(path: str, payload: dict | None = None, token: str | None = None) -> dict:
    """Send one HTTPS request to the fixed EU endpoint. Never log bodies or follow redirects."""
    headers = {"User-Agent": "Server4/1.0", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload)
    connection = HTTPSConnection(HOST, timeout=10)
    try:
        connection.request("POST" if body else "GET", path, body=body, headers=headers)
        response = connection.getresponse()
        if not 200 <= response.status < 300:
            raise RuntimeError(f"Infisical EU returned HTTP {response.status}")
        return json.loads(response.read())
    finally:
        connection.close()


def login(identity: dict) -> str:
    """Exchange the machine identity for a short-lived access token."""
    data = {key: identity[key] for key in ("clientId", "clientSecret")}
    return request("/api/v1/auth/universal-auth/login", data)["accessToken"]


def fetch_settings(identity: dict) -> dict[str, str]:
    """Read only the required names from the project root in the dev environment."""
    query = urlencode(dict(projectId=identity["projectId"], environment="dev", secretPath="/",
                           recursive="false", includeImports="false", expandSecretReferences="false",
                           includePersonalOverrides="false", viewSecretValue="true"))
    result = request("/api/v4/secrets?" + query, token=login(identity))
    return {item["secretKey"]: item["secretValue"] for item in result["secrets"]
            if item["secretKey"] in KEYS and not item.get("secretValueHidden")}
