"""A stand-in for Cloudflare Access in tests: a key pair of our own signs the JWTs, and
conftest points the app's key lookup at its public half."""

import time
from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

TEAM = "test-team.cloudflareaccess.com"
AUD = "test-aud-tag"
OWNER = "owner@example.com"
JWT = "Cf-Access-Jwt-Assertion"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(email: str = OWNER, *, audience: str = AUD, issuer: str = f"https://{TEAM}",
          expires_in: int = 3600, key=KEY) -> str:
    now = int(time.time())
    claims = {"email": email, "aud": [audience], "iss": issuer, "iat": now, "exp": now + expires_in}
    return jwt.encode(claims, key, algorithm="RS256")


def headers(email: str = OWNER) -> dict[str, str]:
    """What Cloudflare Access adds to every request it lets through."""
    return {JWT: token(email)}


class FakeKeys:
    """Replaces PyJWKClient: hands out the test key instead of fetching the team's keys."""

    def __init__(self, uri: str, **_kwargs):
        assert uri == f"https://{TEAM}/cdn-cgi/access/certs"

    def get_signing_key_from_jwt(self, _token: str):
        return SimpleNamespace(key=KEY.public_key())
