"""Boundaries of the website's place on the production server (docs/WEBSITE_SERVER.md)."""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "deploy/website"


class WebsiteServerTests(unittest.TestCase):
    def test_scripts_parse(self):
        for script in FOLDER.glob("*.sh"):
            subprocess.run(["bash", "-n", str(script)], check=True)

    def test_only_caddy_is_public_and_cannot_reach_the_bot(self):
        web, caddy = (FOLDER / "compose.yaml").read_text().split("\n  caddy:\n")
        self.assertNotIn("ports:", web)
        self.assertIn("networks: [bot, edge]", web)
        self.assertIn("networks: [edge]", caddy)
        self.assertIn("profiles: [public]", caddy)
        self.assertRegex(caddy, r"image: caddy:[\d.]+-alpine@sha256:[0-9a-f]{64}")
        for text in (web, caddy):
            self.assertIn("read_only: true", text)
            self.assertIn("cap_drop: [ALL]", text)
        self.assertNotIn("docker.sock", web + caddy)
        self.assertNotIn("/opt/gamerhq/", web + caddy)

    def test_staging_is_reachable_only_from_the_server_itself(self):
        text = (FOLDER / "compose.staging.yaml").read_text()
        self.assertEqual(re.findall(r"ports: (.*)", text), ['["127.0.0.1:13100:3000"]'])
        self.assertIn("name: gamerhq-staging-private", text)
        self.assertIn("read_only: true", text)
        self.assertNotIn("/opt/gamerhq/", text)

    def test_production_accepts_only_the_version_on_staging(self):
        program = (FOLDER / "gamerhq-web-release.sh").read_text()
        check = program.index("this version is not running on Staging")
        self.assertLess(check, program.index("docker load"))

    def test_bot_compose_stays_unchanged_for_normal_releases(self):
        bot = (ROOT / "compose.yaml").read_text()
        self.assertNotIn("networks:", bot)
        self.assertNotIn("ports:", bot)

    def test_github_key_can_only_ask_for_three_operations(self):
        program = (FOLDER / "gamerhq-web-release.sh").read_text()
        pattern = re.search(r'"\$2" =~ (\^\(staging.*\$) \]\]', program)[1].replace("\\ ", " ")
        commit, digest = "a" * 40, "b" * 64
        for allowed in ("staging status", "production rollback", f"staging deploy {commit} {digest}"):
            self.assertRegex(allowed, pattern)
        for denied in ("", "status", "production go-live", "production take-down", "staging apply-settings",
                       "staging status; id", f"staging deploy {commit}", f"production deploy main {digest}"):
            self.assertNotRegex(denied, pattern)

    def test_secret_is_never_a_command_argument_or_output(self):
        script = (FOLDER / "bot-api-production.sh").read_text()
        self.assertIn('--env-file "$ACCESS"', script)
        self.assertNotRegex(script, r"--env[ =](?!-file)")
        for line in script.splitlines():
            if "$SECRET" in line and ("echo" in line or "printf" in line):
                self.assertTrue(line.rstrip().endswith('> "$ACCESS"') or line.startswith("        echo"), line)

    def test_client_secret_is_typed_hidden_and_never_printed(self):
        script = (FOLDER / "sign-in.sh").read_text()
        self.assertIn("read -r -s -p 'Client Secret", script)
        for line in script.splitlines():
            if "$SECRET" in line:
                self.assertTrue(line.lstrip().startswith(("[[ ", "printf ", '"$ID" "$SECRET"')), line)
        self.assertNotRegex(script, r'echo[^\n]*\$(SECRET|SESSION)\b')

    def test_sign_in_addresses_match_the_website(self):
        script = (FOLDER / "sign-in.sh").read_text()
        guide = (ROOT / "docs/WEBSITE_SERVER.md").read_text()
        for address in re.findall(r"ADDRESS=(\S+)", script):
            self.assertIn(address + "/api/auth/discord/callback", guide)

    def test_going_back_restores_the_previous_application_id(self):
        script = (FOLDER / "bot-api-staging.sh").read_text()
        self.assertIn('SIGN_IN="$FOLDER/bot-sign-in-$CLIENT_ID-edit-$EDIT.json"', script)


if __name__ == "__main__":
    unittest.main()
