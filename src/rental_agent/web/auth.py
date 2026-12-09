"""Sign-in through Cloudflare Access.

The app has no login of its own. Cloudflare Access sits in front of the tunnel hostname, asks
the person to prove their email (a one-time code or an identity provider), and only lets
through the emails its policy allows. On every request it forwards, Access adds a JWT signed
with the team's keys in the Cf-Access-Jwt-Assertion header.

The app checks that JWT: the signature against the team's public keys, the issuer, the
expiry, and the audience (the AUD tag of this app's Access application, so a token issued for
another app of the same team is refused). The plain Cf-Access-Authenticated-User-Email header
is never trusted: anything that reaches the container without going through Cloudflare could
set it.

Two settings, from the environment or the env file. Neither is a secret:
  CF_ACCESS_TEAM_DOMAIN  <team>.cloudflareaccess.com
  CF_ACCESS_AUD          the Application Audience (AUD) tag of the Access application
"""

import jwt
from jwt import PyJWKClient

from rental_agent.config import setting

JWT_HEADER = "Cf-Access-Jwt-Assertion"


class AccessVerifier:
    def __init__(self, team_domain: str, audience: str):
        team_domain = team_domain.strip().removeprefix("https://").rstrip("/")
        self.issuer = f"https://{team_domain}"
        self.audience = audience.strip()
        # Keeps the team's public keys for an hour; a token signed with a new key fetches again.
        self.keys = PyJWKClient(f"{self.issuer}/cdn-cgi/access/certs", lifespan=3600)

    @classmethod
    def from_settings(cls) -> "AccessVerifier":
        team_domain, audience = setting("CF_ACCESS_TEAM_DOMAIN"), setting("CF_ACCESS_AUD")
        if not team_domain or not audience:
            raise RuntimeError("CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD must be set in the env "
                               "file (SETUP.md, section 2), then run `make up`")
        return cls(team_domain, audience)

    def email(self, token: str) -> str | None:
        """The signed-in email, or None when the token is missing, forged, expired or for
        another application. Blocking: it may fetch the team's keys."""
        if not token:
            return None
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.audience,
                                issuer=self.issuer, options={"require": ["exp", "iat", "aud", "iss"]})
        except jwt.PyJWTError:
            return None
        email = claims.get("email")
        return email.strip().lower() if isinstance(email, str) and email.strip() else None
