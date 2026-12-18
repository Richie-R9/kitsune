"""Extension build variants (scripts/build_extension.py)."""
import importlib.util
import json
import re
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_extension", ROOT / "scripts" / "build_extension.py")
build_extension = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_extension)


class BuildExtensionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def build(self, variant, version="9.9.9"):
        return build_extension.build(variant, Path(self.tmp.name) / variant, version)

    def test_signed_build_has_no_code_execution(self):
        out = self.build("signed")
        content = (out / "content" / "content.js").read_text(encoding="utf-8")
        self.assertNotIn("eval(", content)
        self.assertNotIn(build_extension.START, content)
        self.assertIn("const KITSUNE_BUILD = 'signed';", content)
        self.assertIn("const KITSUNE_BUILD = 'signed';", (out / "background" / "background.js").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((out / "manifest.json").read_text(encoding="utf-8"))["version"], "9.9.9")

    def test_background_build_uses_on_demand_scripts_and_reduced_permissions(self):
        out = self.build("background")
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        gecko = manifest["browser_specific_settings"]["gecko"]
        self.assertEqual(gecko["id"], "background@kitsune.local")
        self.assertNotIn("update_url", gecko)
        self.assertNotIn("content_scripts", manifest)
        self.assertNotIn("optional_permissions", manifest)
        self.assertFalse(set(manifest["permissions"]) & {"cookies", "clipboardRead", "clipboardWrite",
                                                         "sessions", "downloads", "browsingData", "history"})
        self.assertIn("background/private.js", manifest["background"]["scripts"])
        self.assertTrue((out / "kitsune-workspace.html").is_file())
        self.assertNotIn("<script", (out / "kitsune-workspace.html").read_text().lower())
        for file in manifest["background"]["scripts"]:
            self.assertTrue((out / file).is_file())
        self.assertNotIn("eval(", (out / "content/content.js").read_text(encoding="utf-8"))

    def test_dev_build_keeps_javascript_tools(self):
        out = self.build("dev")
        content = (out / "content" / "content.js").read_text(encoding="utf-8")
        self.assertEqual(content.count("eval("), 2)
        self.assertIn("const KITSUNE_BUILD = 'dev';", content)

    def test_only_signed_build_has_update_url(self):
        signed = json.loads((self.build("signed") / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(signed["browser_specific_settings"]["gecko"]["update_url"], build_extension.UPDATE_URL)
        self.assertEqual(signed["browser_specific_settings"]["gecko"]["id"], "kitsune@junyeong-nero.github.io")
        for manifest in (
            json.loads((self.build("dev") / "manifest.json").read_text(encoding="utf-8")),
            json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8")),
        ):
            self.assertNotIn("update_url", manifest["browser_specific_settings"]["gecko"])

    def test_firefox_builds_leave_out_chrome_files(self):
        for variant in ("signed", "dev"):
            with self.subTest(variant):
                self.assertFalse((self.build(variant) / "chrome").exists())

    def test_chrome_build_is_mv3(self):
        out = self.build("chrome")
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(manifest["version"], "9.9.9")
        self.assertEqual(manifest["background"], {"service_worker": "chrome/service-worker.js"})
        self.assertEqual(manifest["host_permissions"], ["<all_urls>"])
        self.assertIn("scripting", manifest["permissions"])
        for dropped in ("<all_urls>", "webRequestBlocking", "theme"):
            self.assertNotIn(dropped, manifest["permissions"])
        self.assertIn("action", manifest)
        self.assertNotIn("browser_action", manifest)
        # MV3 takes the pages' policy as an object; none of the extension's pages loads in a frame.
        self.assertEqual(manifest["content_security_policy"],
                         {"extension_pages": "script-src 'self'; object-src 'self'; frame-ancestors 'none';"})
        self.assertNotIn("browser_specific_settings", manifest)
        isolated = [entry for entry in manifest["content_scripts"] if "world" not in entry]
        for entry in isolated:
            self.assertEqual(entry["js"][0], "chrome/compat.js")
        # content.js again in the main world, under another name (Chrome injects a file once).
        main = [entry for entry in manifest["content_scripts"] if entry.get("world") == "MAIN"]
        self.assertEqual([entry["js"] for entry in main], [[build_extension.CHROME_PAGE_WORLD]])
        # The copy differs only in its main-world marker.
        content = (out / "content" / "content.js").read_text(encoding="utf-8")
        page_world = (out / build_extension.CHROME_PAGE_WORLD).read_text(encoding="utf-8")
        self.assertIn(build_extension.MAIN_WORLD_LINE, content)
        self.assertEqual(page_world, content.replace(build_extension.MAIN_WORLD_LINE,
                                                     "const KITSUNE_MAIN_WORLD = true;"))
        # Every file the manifest names is in the build.
        for name in [manifest["background"]["service_worker"],
                     *(name for entry in manifest["content_scripts"] for name in entry["js"])]:
            self.assertTrue((out / name).is_file(), name)

    def test_chrome_service_worker_loads_the_firefox_background_scripts(self):
        firefox = json.loads((build_extension.SOURCE / "manifest.json").read_text(encoding="utf-8"))
        worker = (self.build("chrome") / build_extension.CHROME_SERVICE_WORKER).read_text(encoding="utf-8")
        self.assertNotIn(build_extension.BACKGROUND_SCRIPTS_LINE, worker)
        scripts = json.loads(re.search(r"^const BACKGROUND_SCRIPTS = (\[.*\]);$", worker, re.M).group(1))
        self.assertEqual(scripts, firefox["background"]["scripts"])

    def test_chrome_build_strips_dev_only_code(self):
        out = self.build("chrome")
        for name in build_extension.BUILD_FILES:
            text = (out / name).read_text(encoding="utf-8")
            self.assertIn("const KITSUNE_BUILD = 'chrome';", text)
            self.assertNotIn(build_extension.START, text)

    def test_chrome_pages_load_compat_first(self):
        out = self.build("chrome")
        for page in build_extension.CHROME_PAGES:
            scripts = re.findall(r'<script src="([^"]+)"', (out / page).read_text(encoding="utf-8"))
            self.assertEqual(scripts[0], "../chrome/compat.js", page)

    def test_markers_must_balance(self):
        for text, message in (
            ("// @kitsune-dev-only:start\nx\n", "unterminated"),
            ("x\n// @kitsune-dev-only:end\n", "without"),
            ("// @kitsune-dev-only:start\n// @kitsune-dev-only:start\n", "nested"),
        ):
            with self.subTest(message), self.assertRaisesRegex(build_extension.BuildError, message):
                build_extension.strip_dev_only(text, "x.js")

    def test_forbidden_patterns_fail_the_signed_build(self):
        out = Path(self.tmp.name) / "bad"
        out.mkdir()
        (out / "a.js").write_text("el.innerHTML = html;\nsetTimeout('x()', 1);\n")
        with self.assertRaisesRegex(build_extension.BuildError, "innerHTML.*\n.*string timer"):
            build_extension.check_signed(out)

    def test_no_extension_resource_loads_in_a_frame(self):
        # Agent JavaScript (developer build) runs in the content script's world, which may load the
        # extension's own files in a frame and reach that frame's extension API, storage included.
        for variant in ("dev", "signed"):
            manifest = json.loads((self.build(variant) / "manifest.json").read_text(encoding="utf-8"))
            self.assertIn("frame-ancestors 'none'", manifest["content_security_policy"], variant)
            self.assertNotIn("web_accessible_resources", manifest)

    def test_repository_manifest_matches_project_version(self):
        manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], build_extension.project_version())


if __name__ == "__main__":
    unittest.main()
