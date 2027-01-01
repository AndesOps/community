"""Invite to the organization the person who opened an issue.

It uses only the identifier of the account, never the text of the issue, and always invites with
the role of a normal member.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request

WELCOME = """Welcome to AndesOps! GitHub has sent you an invitation.

1. Accept it at {link}. It expires in 7 days.
2. To show AndesOps in your profile, make your membership public at {people}.
3. Try AndesOps with `pip install andesops` and [this guide]({guide}), and [tell us how it went]({review}).
4. Found a problem, or have an idea? [Report it here]({report}).

_¡Te damos la bienvenida a AndesOps! Acepta la invitación en el primer enlace; vence en 7 días. Si
encuentras un problema o tienes una idea, [escríbenos aquí]({report}), también en español._"""
PENDING = """You already have an invitation waiting. Accept it at {link}.

_Ya tienes una invitación pendiente. Acéptala en el enlace._"""
MEMBER = """You are already a member of AndesOps.

_Ya eres miembro de AndesOps._"""
FAILED = """We could not send the invitation now. This issue stays open and a maintainer will review it.

_No pudimos enviar la invitación ahora. Una persona del equipo lo revisará._"""
GUIDE = "https://github.com/AndesOps/andesops-docs/blob/main/docs/getting-started.md"
REPORT = "https://github.com/AndesOps/andesops/issues/new/choose"
REVIEW = "https://github.com/AndesOps/.github/issues/new?template=first-review.yml"


class RequestError(Exception):
    """GitHub rejected a request; the argument is the HTTP status."""


def request(api, token, method, path, body=None):
    call = urllib.request.Request(
        api + path, method=method, data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "andesops-community"})
    try:
        with urllib.request.urlopen(call, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RequestError(error.code) from None
    except (OSError, ValueError):
        raise RequestError(0) from None


def membership(api, token, organization, login):
    """`active`, `pending`, or None for someone who is not a member."""
    try:
        return request(api, token, "GET", f"/orgs/{organization}/memberships/{login}")["state"]
    except RequestError as error:
        if error.args[0] == 404:
            return None
        raise


def main(env):
    api = env.get("GITHUB_API_URL", "https://api.github.com")
    organization, login = env["ORGANIZATION"], env["USER_LOGIN"]
    issue, user = int(env["ISSUE"]), int(env["USER_ID"])
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in (organization, login)):
        raise SystemExit("Unexpected account name.")
    repository = env["GITHUB_REPOSITORY"]
    invited = True
    try:
        state = membership(api, env["MEMBERS_TOKEN"], organization, login)
        if state is None:
            # Creating an invitation cannot change the role of someone who is already a member.
            request(api, env["MEMBERS_TOKEN"], "POST", f"/orgs/{organization}/invitations",
                    {"invitee_id": user, "role": "direct_member"})
        text = {None: WELCOME, "pending": PENDING}.get(state, MEMBER)
    except RequestError as error:
        print(f"::error title=Invitation::GitHub answered {error.args[0] or 'nothing valid'}.")
        invited, text = False, FAILED
    text = text.format(link=f"https://github.com/orgs/{organization}/invitation",
                       people=f"https://github.com/orgs/{organization}/people", guide=GUIDE,
                       report=REPORT, review=REVIEW)
    path = f"/repos/{repository}/issues/{issue}"
    request(api, env["ISSUES_TOKEN"], "POST", path + "/comments", {"body": text})
    if invited:
        request(api, env["ISSUES_TOKEN"], "PATCH", path,
                {"state": "closed", "state_reason": "completed"})
    return 0 if invited else 1


if __name__ == "__main__":
    try:
        sys.exit(main(os.environ))
    except RequestError as error:
        sys.exit(f"GitHub did not accept the answer in the issue ({error.args[0]}).")
