import contextlib
import importlib.util
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("invite", ROOT / "scripts" / "invite.py")
invite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(invite)
MEMBERSHIP, INVITATIONS = "/orgs/AndesOps/memberships/some-one", "/orgs/AndesOps/invitations"
ISSUE = "/repos/AndesOps/community/issues/7"


class GitHub(BaseHTTPRequestHandler):
    """Records the calls and answers like the GitHub API."""

    def handle_any(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
        token = self.headers["Authorization"].removeprefix("Bearer ")
        self.server.calls.append((self.command, self.path, token, body))
        status, answer = self.server.answers.get(self.path, (200, {}))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    do_GET = do_POST = do_PATCH = handle_any

    def log_message(self, *args):
        pass


class InviteTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), GitHub)
        self.server.calls, self.server.answers = [], {MEMBERSHIP: (404, {})}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def run_invite(self, **changes):
        env = {"GITHUB_API_URL": f"http://127.0.0.1:{self.server.server_port}",
               "GITHUB_REPOSITORY": "AndesOps/community", "ORGANIZATION": "AndesOps",
               "MEMBERS_TOKEN": "members", "ISSUES_TOKEN": "issues", "ISSUE": "7",
               "USER_ID": "42", "USER_LOGIN": "some-one", **changes}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = invite.main(env)
        self.assertNotIn("members", out.getvalue())
        return code

    def paths(self):
        return [call[:2] for call in self.server.calls]

    def test_a_new_person_is_invited_as_a_normal_member(self):
        self.assertEqual(self.run_invite(), 0)
        self.assertEqual(self.server.calls[1], (
            "POST", INVITATIONS, "members", {"invitee_id": 42, "role": "direct_member"}))
        comment = self.server.calls[2]
        self.assertEqual(comment[:3], ("POST", ISSUE + "/comments", "issues"))
        self.assertIn("https://github.com/orgs/AndesOps/invitation", comment[3]["body"])
        self.assertIn("https://github.com/AndesOps/andesops/issues/new/choose", comment[3]["body"])
        self.assertNotIn("{", comment[3]["body"])
        self.assertEqual(self.server.calls[3][:3], ("PATCH", ISSUE, "issues"))
        self.assertEqual(self.server.calls[3][3]["state"], "closed")

    def test_members_and_pending_invitations_are_not_invited_again(self):
        for state, text in (("active", "already a member"), ("pending", "invitation waiting")):
            with self.subTest(state=state):
                self.server.calls.clear()
                self.server.answers[MEMBERSHIP] = (200, {"state": state, "role": "admin"})
                self.assertEqual(self.run_invite(), 0)
                self.assertNotIn(("POST", INVITATIONS), self.paths())
                self.assertIn(text, self.server.calls[1][3]["body"])
                self.assertEqual(self.paths()[-1], ("PATCH", ISSUE))

    def test_a_rejected_invitation_leaves_the_issue_open(self):
        for status in (403, 422, 500):
            with self.subTest(status=status):
                self.server.calls.clear()
                self.server.answers[INVITATIONS] = (status, {"message": "private detail"})
                self.assertEqual(self.run_invite(), 1)
                self.assertEqual(self.paths()[-1], ("POST", ISSUE + "/comments"))
                self.assertNotIn("private detail", self.server.calls[-1][3]["body"])

    def test_an_unclear_membership_does_not_invite(self):
        self.server.answers[MEMBERSHIP] = (403, {})
        self.assertEqual(self.run_invite(), 1)
        self.assertNotIn(("POST", INVITATIONS), self.paths())

    def test_unexpected_names_stop_before_any_request(self):
        for name in ("a/../../x", "a b", "", "a\n"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.run_invite(USER_LOGIN=name)
        self.assertEqual(self.server.calls, [])


class WorkflowTests(unittest.TestCase):
    def test_the_form_starts_the_workflow(self):
        form = (ROOT / ".github/ISSUE_TEMPLATE/join.yml").read_text()
        workflow = (ROOT / ".github/workflows/invite.yml").read_text()
        self.assertIn("labels: [join]", form)
        self.assertIn("github.event.label.name == 'join'", workflow)

    def test_the_text_of_the_person_never_reaches_the_job(self):
        workflow = (ROOT / ".github/workflows/invite.yml").read_text()
        self.assertNotIn("issue.body", workflow)
        self.assertNotIn("issue.title", workflow)


if __name__ == "__main__":
    unittest.main()
