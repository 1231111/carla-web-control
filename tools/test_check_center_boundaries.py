"""Negative fixtures for stage 1 AST lint; never imports business applications."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import unittest

from tempfile import TemporaryDirectory

from check_center_boundaries import frontend_discovery_errors, in_scope, inspect_sources, python_lint


ROOT = Path(__file__).resolve().parents[1]
FRONT = "apps/sim-workstation/src/modules/scene-assets/models/example.ts"
BACK = "modules/platform/services/platform-api/modules/platform/modules/scene_assets/domain/example.py"


def frontend(source, *, path=FRONT, baseline=None):
    result = subprocess.run(["node", str(ROOT / "tools/check_center_boundaries.mjs")],
                            input=json.dumps({"files": [{"path": path, "source": source, "baseline": baseline}]}),
                            text=True, capture_output=True, encoding="utf-8", check=True)
    return json.loads(result.stdout)["errors"]


class PythonLintTests(unittest.TestCase):
    def test_python_syntax_is_rejected(self):
        self.assertTrue(any("syntax" in item for item in python_lint(BACK, "def broken(:\n", None)))

    def test_python_private_import_rejected_public_port_allowed(self):
        private = "from modules.platform.modules.scenarios.domain.catalog import query\n"
        public = "from modules.platform.modules.scenarios.api.catalog_port import query\n"
        self.assertTrue(python_lint(BACK, private, None))
        self.assertFalse(python_lint(BACK, public, None))
        self.assertTrue(python_lint(BACK, "from ...scenarios.domain.catalog import query\n", None))

    def test_unchanged_legacy_import_is_debt_but_new_private_edge_fails(self):
        old = "from modules.platform.modules.scenarios.domain.catalog import query\n"
        self.assertFalse(python_lint(BACK, old, old))
        self.assertTrue(python_lint(BACK, old + "from modules.platform.modules.tasks.domain.runs import create\n", old))

    def test_function_80_passes_81_fails_including_decorators(self):
        source = "@decorate\ndef run():\n" + "    pass\n" * 78
        self.assertFalse(python_lint(BACK, source, None))
        self.assertTrue(any("max 80" in item for item in python_lint(BACK, source + "    pass\n", None)))

    def test_debugger_and_out_of_scope_paths(self):
        self.assertTrue(python_lint(BACK, "breakpoint()\n", None))
        self.assertFalse(in_scope("modules/platform/services/platform-api/app/main.py"))
        self.assertTrue(in_scope(BACK))
        self.assertTrue(in_scope("apps/sim-workstation/src/router.ts"))

    def test_file_800_passes_801_fails(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "example.py").write_text("# fixture\n" * 800, encoding="utf-8")
            self.assertFalse(inspect_sources(root, "no-base", ["example.py"]))
            (root / "example.py").write_text("# fixture\n" * 801, encoding="utf-8")
            self.assertTrue(any("max 800" in item for item in inspect_sources(root, "no-base", ["example.py"])))

    def test_deleted_pages_cannot_leave_module_test_discovery_empty(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            module = root / "apps/sim-workstation/src/modules/scenarios"
            module.mkdir(parents=True)
            (module / "module.json").write_text(json.dumps({"testDiscovery": {"include": ["**/*.test.ts"]}}))
            deleted = ["apps/sim-workstation/src/modules/scenarios/views/old.test.ts"]
            self.assertTrue(frontend_discovery_errors(root, deleted))
            (module / "api.test.ts").write_text("test('contract')")
            self.assertFalse(frontend_discovery_errors(root, deleted))

    def test_deleted_page_cannot_leave_empty_manifest_business_directory(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            module = root / "apps/sim-workstation/src/modules/scenarios"
            (module / "views").mkdir(parents=True)
            (module / "api.test.ts").write_text("test('contract')")
            manifest = {"businessDirectories": ["views"], "testDiscovery": {"include": ["**/*.test.ts"]}}
            (module / "module.json").write_text(json.dumps(manifest))
            affected = ["apps/sim-workstation/src/modules/scenarios/views/old.vue"]
            self.assertTrue(any("business directory" in item for item in frontend_discovery_errors(root, affected)))


class FrontendLintTests(unittest.TestCase):
    def test_private_import_export_dynamic_and_alias_fail(self):
        for source in (
            "import x from '../../scenarios/stores/scenarios'",
            "export * from '../../scenarios/views/ScenariosView.vue'",
            "const x = import('../../scenarios/api/client')",
            "import x from '@/modules/scenarios/stores/scenarios'",
            "const x = require('../../scenarios/views/ScenariosView.vue')",
            "type Scene = import('../../scenarios/stores/scenarios').Scene",
        ):
            with self.subTest(source=source):
                self.assertTrue(any("public" in item for item in frontend(source)))

    def test_public_type_and_api_imports_and_host_composition_pass(self):
        self.assertFalse(frontend("import type { Scene } from '../../scenarios/contracts/index'\n"
                                  "export { api } from '../../scenarios/api/index'"))
        self.assertFalse(frontend("const page = () => import('./modules/scenarios/views/ScenariosView.vue')",
                                  path="apps/sim-workstation/src/router.ts"))

    def test_unchanged_debt_does_not_exempt_new_duplicate_edge(self):
        source = "import x from '../../scenarios/stores/scenarios'\n"
        self.assertFalse(frontend(source, baseline=source))
        self.assertTrue(frontend(source + "export * from '../../scenarios/stores/scenarios'", baseline=source))

    def test_dynamic_nonliteral_is_not_an_escape(self):
        self.assertTrue(any("literal" in item for item in frontend("const page = import(path)")))

    def test_typescript_and_vue_template_syntax_are_checked(self):
        self.assertTrue(any("syntax" in item for item in frontend("const x: = 1")))
        self.assertTrue(any("syntax" in item for item in frontend("<template><div></template>", path=FRONT + ".vue")))

    def test_typescript_vue_templates_accept_non_null_model_targets(self):
        for script in ("<script setup lang='ts'>const row = { value: 1 }</script>",
                       "<script lang='ts'>export default {}</script>"):
            with self.subTest(script=script):
                source = script + '<template><input v-model="row!.value" /></template>'
                self.assertFalse(frontend(source, path=FRONT + ".vue"))

    def test_javascript_vue_templates_reject_typescript_only_expressions(self):
        for script in ("<script setup>const row = { value: 1 }</script>",
                       "<script lang='js'>export default {}</script>"):
            for template in ('<input v-model="row!.value" />', '{{ row as Value }}'):
                with self.subTest(script=script, template=template):
                    errors = frontend(script + '<template>' + template + '</template>', path=FRONT + ".vue")
                    self.assertTrue(any("template syntax" in error for error in errors))

    def test_typescript_vue_templates_still_reject_invalid_models_and_expressions(self):
        script = "<script setup lang='ts'>const row = { value: 1 }</script>"
        for template in ('<input v-model="row!.value + 1" />', '{{ row as }}'):
            with self.subTest(template=template):
                errors = frontend(script + '<template>' + template + '</template>', path=FRONT + ".vue")
                self.assertTrue(any("template syntax" in error for error in errors))

    def test_debugger_console_and_function_81_are_rejected(self):
        self.assertTrue(any("debugger" in item for item in frontend("debugger")))
        self.assertTrue(any("console" in item for item in frontend("console.log('debug')")))
        self.assertTrue(any("console" in item for item in frontend("console['log']('debug')")))
        source = "function run() {\n" + "  const x = 1\n" * 78 + "}\n"
        self.assertFalse(frontend(source))
        self.assertTrue(any("max 80" in item for item in frontend(source.replace("}\n", "  return 1\n}\n"))))

    def test_vue_scripts_and_css_are_parsed(self):
        source = "<script setup lang='ts'>\nconst x: = 1\n</script><template><div /></template>"
        self.assertTrue(any("syntax" in item for item in frontend(source, path=FRONT + ".vue")))
        self.assertTrue(any("CSS syntax" in item for item in frontend("a { color: red", path=FRONT + ".css")))

    def test_deleted_source_imports_are_checked_in_unchanged_survivors(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "apps/sim-workstation/src"
            source.mkdir(parents=True)
            (source / "router.ts").write_text("const page = () => import('./modules/scenarios/views/Old.vue')")
            deleted = ["apps/sim-workstation/src/modules/scenarios/views/Old.vue"]
            result = subprocess.run(["node", str(ROOT / "tools/check_center_boundaries.mjs")],
                                    input=json.dumps({"root": str(root), "files": [], "deleted": deleted}),
                                    text=True, capture_output=True, encoding="utf-8", check=True)
            self.assertTrue(any("deleted source" in item for item in json.loads(result.stdout)["errors"]))

    def test_editor_deleted_imports_are_checked_without_treating_api_urls_as_modules(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = "modules/scene-editor/services/scene-editor-service/web/src/"
            source = root / prefix
            source.mkdir(parents=True)
            (source / "entry.ts").write_text("import { old } from '@/legacyEditor'\nfetch('/api/v1/scenarios')")
            result = subprocess.run(["node", str(ROOT / "tools/check_center_boundaries.mjs")],
                                    input=json.dumps({"root": str(root), "files": [], "deleted": [prefix + "legacyEditor.ts"]}),
                                    text=True, capture_output=True, encoding="utf-8", check=True)
            errors = json.loads(result.stdout)["errors"]
            self.assertEqual(1, len(errors))
            self.assertIn("@/legacyEditor", errors[0])


if __name__ == "__main__":
    unittest.main()
