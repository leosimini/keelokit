"""HARN-033's lint enforcer against real presets and plugins: JavaScript-language files that aren't scripts, plugins
linting their own files through their own parser, @antfu/eslint-config and eslint-plugin-format. Split from
test_doctor_lint (their npm package sets made it the slowest module, one CI shard past its timeout); the same
LintEnforcer helpers, run once per doctor copy. Only the tests defined here load (load_tests): test_doctor_lint's
own run there."""
import unittest

import test_doctor_lint as base
from test_doctor_lint import ESLINT


class PresetEnforcer(base.LintEnforcer):
    # --- Final breaker at 55fc61d: JavaScript-language files that aren't scripts (jsonc, yaml parsers) -----------

    PARSERS = (ESLINT, "@eslint/js@10.0.1", "eslint-plugin-jsonc@2.21.1", "eslint-plugin-yml@1.19.1")
    PARSER_PRESETS = ("import js from '@eslint/js';\nimport jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                      "export default [js.configs.recommended, ...jsonc.configs['flat/recommended-with-json'],\n"
                      "  ...yml.configs['flat/recommended'], { rules: { 'no-restricted-syntax': ['error', 'WithStatement'] } },\n")

    def test_HARN_033_H33_9_1_a_core_rule_on_only_for_parsed_json_and_yaml_is_an_error(self):
        """jsonc's and yml's presets lint .json and .yml as JavaScript through their parsers: a core rule off for every
        script and on only there is enforced nowhere."""
        config = self.PARSER_PRESETS + "  { files: ['**/*.{js,mjs,cjs}'], rules: { 'no-restricted-syntax': 'off' } }];\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS, rules=("no-restricted-syntax",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_9_2_with_no_script_but_the_config_a_core_rule_on_parsed_json_and_yaml_is_an_error(self):
        config = self.PARSER_PRESETS + "];\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"package.json": '{"name": "x"}\n', "ci.yml": "a: 1\n"},
                                             eslint=self.PARSERS, rules=("no-restricted-syntax",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_9_3_a_hand_written_parser_recipe_does_not_make_json_and_yaml_scripts(self):
        config = ("import jsoncParser from 'jsonc-eslint-parser';\nimport yamlParser from 'yaml-eslint-parser';\n"
                  "const rules = { 'no-restricted-syntax': ['error', 'WithStatement'] };\n"
                  "export default [{ files: ['**/*.json'], languageOptions: { parser: jsoncParser }, rules },\n"
                  "  { files: ['**/*.yml'], languageOptions: { parser: yamlParser }, rules }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS, rules=("no-restricted-syntax",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    MD_PARSERS = (ESLINT, "@eslint/js@10.0.1", "@eslint/markdown@7.5.1", "eslint-plugin-jsonc@2.21.1", "eslint-plugin-yml@1.19.1")

    def test_HARN_033_H33_9_5_json_and_yaml_code_blocks_linted_with_the_rule_do_not_replace_the_readme(self):
        """Breaker round 9: markdown's json and yaml fences, which jsonc's and yml's presets lint as JavaScript with a
        core rule on, are blocks linted with it: the README is no file a processor lints without it."""
        config = ("import js from '@eslint/js';\nimport markdown from '@eslint/markdown';\nimport jsonc from 'eslint-plugin-jsonc';\n"
                  "import yml from 'eslint-plugin-yml';\n"
                  "export default [js.configs.recommended, ...markdown.configs.processor, ...jsonc.configs['flat/recommended-with-json'],\n"
                  "  ...yml.configs['flat/recommended'], { rules: { 'no-console': 'error' } }];\n")
        readme = "# Doc\n\nConfigure it:\n\n```json\n{\"port\": 3000}\n```\n\nor:\n\n```yaml\nport: 3000\n```\n"
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                           "README.md": readme}, eslint=self.MD_PARSERS))
            self.assertNotIn("processor lints without it", out)

    def test_HARN_033_H33_9_6_a_json_or_yaml_plugin_s_rule_on_only_for_scripts_is_an_error(self):
        """Breaker round 9: jsonc's and yml's rules turned on by a files-less block with no parser for their files run
        only on scripts, where they never fire."""
        config = ("import jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                  "export default [{ plugins: { jsonc, yml }, rules: { 'jsonc/no-dupe-keys': 'error', 'yml/no-empty-key': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "data.json": '{"a": 1}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS,
                                             rules=("jsonc/no-dupe-keys", "yml/no-empty-key")))
            self.assertEqual(code, 1, out)
            for rid in ("R-1", "R-2"):
                self.assertTrue(any("ERROR" in line for line in self.rule_lines(out, rid)), out)

    def test_HARN_033_H33_10_1_a_yaml_plugin_s_rule_on_only_for_json_and_scripts_is_an_error(self):
        """Breaker round 10: yml's rule turned on by a files-less block beside jsonc's preset, with no parser for the
        YAML files, runs only on scripts and on the JSON jsonc parses, where it never fires."""
        config = ("import jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                  "export default [...jsonc.configs['flat/recommended-with-json'],\n"
                  "  { plugins: { yml }, rules: { 'yml/no-empty-mapping-value': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "data.json": '{"a": 1}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS,
                                             rules=("yml/no-empty-mapping-value",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    TS_PARSERS = (ESLINT, "@eslint/js@10.0.1", "eslint-plugin-jsonc@2.21.1", "eslint-plugin-yml@1.19.1", "typescript-eslint@8.74.0",
                  "typescript@5.9.3")

    def test_HARN_033_H33_12_1_a_js_plugin_s_rule_on_only_for_parsed_json_and_yaml_is_an_error(self):
        """The coordinator's final breaker at 787558e: the template's own `@typescript-eslint/no-explicit-any`, off for
        every script, read as on through the .json and .yml jsonc's and yml's presets lint as JavaScript."""
        config = ("import tseslint from 'typescript-eslint';\nimport jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                  "export default [...jsonc.configs['flat/recommended-with-json'], ...yml.configs['flat/recommended'],\n"
                  "  { plugins: { '@typescript-eslint': tseslint.plugin }, rules: { '@typescript-eslint/no-explicit-any': 'error' } },\n"
                  "  { files: ['**/*.{js,mjs,cjs,ts}'], rules: { '@typescript-eslint/no-explicit-any': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.ts": "export const a: number = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.TS_PARSERS,
                                             rules=("@typescript-eslint/no-explicit-any",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    ANTFU4 = ("9.39.5", "@antfu/eslint-config@4.19.0")
    ANTFU10 = ("10.1.0", "@antfu/eslint-config@10.0.0")
    ANTFU_RULES = ("no-console", "style/semi", "node/prefer-global/process", "unicorn/prefer-node-protocol", "jsonc/no-dupe-keys",
                   "yaml/no-empty-key", "toml/keys-order")
    ANTFU_FILES = {"src/index.js": "export const a = 1\n", "src/b.mjs": "export const b = 2\n", "package.json": '{"name": "x"}\n',
                   "data.json": '{"a": 1}\n', "ci.yml": "a: 1\n", "conf.toml": "a = 1\n", "README.md": "# Doc\n\n```js\nconst c = 1\n```\n"}

    def test_HARN_033_H33_12_2_a_popular_preset_s_plugin_rules_off_for_every_script_are_errors(self):
        """@antfu/eslint-config 4.19 lints JSON, YAML and TOML as JavaScript: its plugin rules off for every script
        read as on there."""
        config = ("import antfu from '@antfu/eslint-config';\n"
                  "export default antfu({}, { files: ['**/*.{js,mjs,cjs,ts,mts,cts,jsx,tsx}', '**/*.md/**'],\n"
                  "  rules: { 'node/prefer-global/process': 'off', 'style/semi': 'off', 'unicorn/prefer-node-protocol': 'off' } });\n")
        rules = ("node/prefer-global/process", "style/semi", "unicorn/prefer-node-protocol")
        for which in self.each():
            code, out = self.ci(self.project(which, config, self.ANTFU_FILES, eslint=self.ANTFU4, rules=rules))
            self.assertEqual(code, 1, out)
            for i in range(1, len(rules) + 1):
                self.assertTrue(any("ERROR" in line for line in self.rule_lines(out, f"R-{i}")), out)

    def test_HARN_033_H33_12_3_antfu_s_presets_still_read_healthy(self):
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu();\n"
        for eslint in (self.ANTFU4, self.ANTFU10):
            for which in self.each():
                code, out = self.ci(self.project(which, config, self.ANTFU_FILES, eslint=eslint, rules=self.ANTFU_RULES))
                self.assertEqual(code, 0, (eslint, out))  # antfu turns some rules off for config files and code blocks:
                for i in range(1, len(self.ANTFU_RULES) + 1):  # real holes, warnings; never an error
                    self.assertFalse(any("ERROR" in line for line in self.rule_lines(out, f"R-{i}")), (eslint, out))

    OWN_PARSERS = ("9.39.1", "@graphql-eslint/eslint-plugin@4.4.0", "graphql@16.11.0", "eslint-plugin-markdownlint@0.9.0",
                   "@html-eslint/eslint-plugin@0.35.0", "@html-eslint/parser@0.35.0", "eslint-plugin-package-json@0.56.0",
                   "jsonc-eslint-parser@2.4.0", "eslint-plugin-json@4.0.1", "eslint-plugin-mdx@3.6.2")
    OWN_CASES = (  # a plugin that provides no languages linting its own files through its own parser or processor
        ("import graphql from '@graphql-eslint/eslint-plugin';\n"
         "export default [{ files: ['**/*.graphql'], languageOptions: { parser: graphql.parser }, plugins: { '@graphql-eslint': graphql },\n"
         "  rules: { '@graphql-eslint/no-anonymous-operations': 'error' } }];\n", "q/query.graphql", "query Q { a }\n",
         "@graphql-eslint/no-anonymous-operations"),
        ("import md from 'eslint-plugin-markdownlint';\nimport parser from 'eslint-plugin-markdownlint/parser.js';\n"
         "export default [{ files: ['**/*.md'], plugins: { markdownlint: md }, languageOptions: { parser },\n"
         "  rules: { 'markdownlint/md001': 'error' } }];\n", "README.md", "# Doc\n", "markdownlint/md001"),
        ("import html from '@html-eslint/eslint-plugin';\nimport parser from '@html-eslint/parser';\n"
         "export default [{ files: ['**/*.html'], plugins: { '@html-eslint': html }, languageOptions: { parser },\n"
         "  rules: { '@html-eslint/require-doctype': 'error' } }];\n", "index.html", "<!DOCTYPE html>\n<html></html>\n",
         "@html-eslint/require-doctype"),
        ("import pj from 'eslint-plugin-package-json';\nimport parser from 'jsonc-eslint-parser';\n"
         "export default [{ files: ['**/package.json'], plugins: { 'package-json': pj }, languageOptions: { parser },\n"
         "  rules: { 'package-json/valid-name': 'error' } }];\n", "package.json", '{"name": "x"}\n', "package-json/valid-name"),
        ("import json from 'eslint-plugin-json';\n"
         "export default [{ files: ['**/*.json'], ...json.configs.recommended }];\n", "data.json", '{"a": 1}\n', "json/*"),
        ("import * as mdx from 'eslint-plugin-mdx';\nexport default [{ ...mdx.flat }];\n", "docs/page.mdx", "# Page\n", "mdx/remark"),
    )

    def test_HARN_033_H33_13_1_a_plugin_linting_its_own_files_through_its_own_parser_reads_healthy(self):
        """Breaker round 12: graphql-eslint, markdownlint, @html-eslint 0.35, package-json, eslint-plugin-json and mdx lint
        their own files through their own parser or processor: their rules are on there."""
        for config, name, text, rule in self.OWN_CASES:
            for which in self.each():
                code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", name: text},
                                                 eslint=self.OWN_PARSERS, rules=(rule,)))
                self.assertEqual(code, 0, (rule, out))
                self.assertEqual(self.rule_lines(out), [], (rule, out))

    def test_HARN_033_H33_13_2_a_parser_without_a_name_on_a_data_file_is_javascript_ish(self):
        """Tightening A: a meta-less parser (here jsonc's without its meta) on .json is read as JavaScript-ish."""
        config = ("import tseslint from 'typescript-eslint';\nimport { parseForESLint } from 'jsonc-eslint-parser';\n"
                  "const parser = { parseForESLint };\n"
                  "export default [{ files: ['**/*.json'], languageOptions: { parser } },\n"
                  "  { plugins: { '@typescript-eslint': tseslint.plugin }, rules: { '@typescript-eslint/no-explicit-any': 'error' } },\n"
                  "  { files: ['**/*.{js,mjs,cjs,ts}'], rules: { '@typescript-eslint/no-explicit-any': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.ts": "export const a: number = 1;\n", "data.json": '{"a": 1}\n'},
                                             eslint=self.TS_PARSERS, rules=("@typescript-eslint/no-explicit-any",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_13_3_package_json_s_rule_counts_on_package_json_only(self):
        """Tightening B: eslint-plugin-package-json's rule on for every JSON file but off for package.json runs nowhere."""
        config = ("import pj from 'eslint-plugin-package-json';\nimport parser from 'jsonc-eslint-parser';\n"
                  "export default [{ files: ['**/*.json'], plugins: { 'package-json': pj }, languageOptions: { parser },\n"
                  "  rules: { 'package-json/valid-name': 'error' } },\n"
                  "  { files: ['**/package.json'], rules: { 'package-json/valid-name': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "data.json": '{"a": 1}\n'}, eslint=self.OWN_PARSERS,
                                             rules=("package-json/valid-name",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    ANTFU10F = ("10.1.0", "@antfu/eslint-config@10.0.0", "eslint-plugin-format@2.0.1")

    def test_HARN_033_H33_13_4_antfu_with_pnpm_and_formatters_reads_without_errors(self):
        """Breaker round 12: antfu 10 turns its pnpm rules on for pnpm-workspace.yaml (yaml-eslint-parser) and its
        formatters on for CSS and HTML (eslint-plugin-format's plain parser)."""
        files = dict(self.ANTFU_FILES, **{"pnpm-workspace.yaml": "packages:\n  - 'packages/*'\ncatalog:\n  left-pad: ^1.0.0\n",
                                          "s.css": "a { color: red; }\n", "index.html": "<!DOCTYPE html>\n<html></html>\n"})
        rules = ("pnpm/yaml-no-unused-catalog-item", "pnpm/yaml-no-duplicate-catalog-item", "format/prettier")
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu({ formatters: { css: true, html: true } });\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU10F, rules=rules))
            for i in range(1, len(rules) + 1):
                self.assertFalse(any("ERROR" in line for line in self.rule_lines(out, f"R-{i}")), out)

    ANTFU_ASTRO = ("10.1.0", "@antfu/eslint-config@10.0.0", "eslint-plugin-format@2.0.1", "eslint-plugin-astro@3.2.3",
                   "astro-eslint-parser@3.2.0", "prettier-plugin-astro@0.14.1", "typescript@5.9.3")

    def test_HARN_033_H33_14_1_a_script_parsed_as_plain_text_is_no_coverage(self):
        """Breaker round 13: antfu's astro formatter lints .astro with its plain-text parser, where no astro, TypeScript
        or core rule fires: a script by its extension, but no coverage. Without the formatter the rule is healthy."""
        files = {"src/index.ts": "export const a = 1\n",
                 "src/P.astro": "---\nconst x = '<b>'\n---\n\n<div set:html={x} set:text={x}></div>\n"}
        for formatter, expect in (("true", 1), ("false", 0)):
            config = ("import antfu from '@antfu/eslint-config'\n\n"
                      f"export default antfu({{ astro: true, typescript: true, formatters: {{ astro: {formatter} }} }})\n")
            for which in self.each():
                code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU_ASTRO,
                                                 rules=("astro/no-conflict-set-directives",)))
                self.assertEqual(code, expect, (formatter, out))
                self.assertEqual(any("ERROR" in line for line in self.rule_lines(out)), bool(expect), (formatter, out))

    def test_HARN_033_H33_15_1_a_plain_parser_under_a_language_that_ignores_it_is_coverage(self):
        """Breaker round 14: antfu 10's markdown formatter puts its plain parser on .md, whose language (markdown/gfm)
        ignores the parser: markdown's rules fire there."""
        files = dict(self.ANTFU_FILES, **{"README.md": "# Doc\n\n### Skipped\n"})
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu({ formatters: true });\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU10F, rules=("markdown/heading-increment",)))
            self.assertFalse(any("ERROR" in line for line in self.rule_lines(out)), out)

    ANTFU4F = ("9.39.5", "@antfu/eslint-config@4.19.0", "eslint-plugin-format@1.5.0", "typescript@5.9.3")

    def test_HARN_033_H33_15_2_antfu_4_s_markdown_under_its_plain_parser_is_no_coverage(self):
        """antfu 4.19 lints .md as JavaScript with its plain parser, where markdown's rules don't fire: still an error."""
        files = {"src/index.ts": "export const a = 1\n", "README.md": "# Title\n\n## A\n\n## A\n"}
        config = ("import antfu from '@antfu/eslint-config'\n\nexport default antfu({ typescript: true, formatters: { markdown: true } },\n"
                  "  { files: ['**/*.md'], rules: { 'markdown/no-duplicate-headings': 'error' } })\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU4F, rules=("markdown/no-duplicate-headings",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_16_1_a_plugin_s_rule_under_another_language_reads_as_not_enabled(self):
        """Known limitation (breaker rounds 15 and 16, the coordinator's call): eslint-plugin-format's rule on .md
        (markdown/gfm) under antfu 10's formatters reads as not enabled, though format 2 runs there: format 1.3.1 runs
        there and checks nothing, and the doctor can't tell them apart without running the rule."""
        files = dict(self.ANTFU_FILES, **{"README.md": "# Doc\n\n* a\n"})
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu({ formatters: true });\n"
        for eslint in (self.ANTFU10F, ("9.39.1", "@antfu/eslint-config@10.0.0", "eslint-plugin-format@1.3.1")):
            for which in self.each():
                code, out = self.ci(self.project(which, config, files, eslint=eslint, rules=("format/prettier",)))
                self.assertEqual(code, 1, (eslint, out))
                self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), (eslint, out))

    ORDINARY = ("9.39.5", "@eslint/js@9.39.1", "typescript-eslint@8.74.0", "typescript@5.9.3", "eslint-plugin-vue@10.5.1",
                "eslint-plugin-react@7.37.5", "eslint-plugin-unicorn@62.0.0", "@eslint/json@0.13.2", "@eslint/markdown@7.5.1",
                "@eslint/css@0.14.1", "eslint-plugin-yml@1.19.1", "eslint-plugin-jsonc@2.21.1")

    def test_HARN_033_H33_10_2_a_json_plugin_s_rule_off_for_some_vue_files_is_a_hole(self):
        """Breaker round 10: jsonc's rules lint a .vue file's <i18n> block: off for some .vue files is a hole there."""
        config = ("import vue from 'eslint-plugin-vue';\nimport jsonc from 'eslint-plugin-jsonc';\n"
                  "export default [...vue.configs['flat/recommended'], ...jsonc.configs['flat/recommended-with-json'],\n"
                  "  { files: ['**/*.json', '**/*.vue'], rules: { 'jsonc/no-dupe-keys': 'error' } },\n"
                  "  { files: ['src/legacy/**'], rules: { 'jsonc/no-dupe-keys': 'off' } }];\n")
        vue = "<template>\n  <p>hi</p>\n</template>\n<script>\nexport default { name: 'A' };\n</script>\n<i18n lang=\"json\">\n{\"a\": 1}\n</i18n>\n"
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export const a = 1;\n", "src/App.vue": vue,
                                                           "src/legacy/Old.vue": vue.replace("'A'", "'B'"),
                                                           "locales/en.json": '{"hi": "Hi"}\n'},
                                           eslint=self.ORDINARY, rules=("jsonc/no-dupe-keys",)))
            [line] = self.rule_lines(out)
            self.assertIn("src/legacy/Old.vue", line)

    def test_HARN_033_H33_9_4_an_ordinary_many_plugin_setup_still_reads_healthy(self):
        """Core and plugin rules on .ts, .jsx and .vue scripts; json, markdown, css; jsonc's and yml's own rules on
        their parsed files: none reads as uncovered."""
        config = ("import js from '@eslint/js';\nimport tseslint from 'typescript-eslint';\nimport vue from 'eslint-plugin-vue';\n"
                  "import react from 'eslint-plugin-react';\nimport unicorn from 'eslint-plugin-unicorn';\n"
                  "import json from '@eslint/json';\nimport markdown from '@eslint/markdown';\nimport css from '@eslint/css';\n"
                  "import yml from 'eslint-plugin-yml';\nimport jsonc from 'eslint-plugin-jsonc';\n"
                  "const code = ['**/*.{js,mjs,ts,jsx,vue}'];\n"
                  "export default [\n"
                  "  { files: code, ...js.configs.recommended },\n"
                  "  ...tseslint.configs.recommended.map((c) => ({ files: code, ...c })),\n"
                  "  ...vue.configs['flat/recommended'].map((c) => ({ files: ['**/*.vue'], ...c })),\n"
                  "  { files: ['**/*.vue'], languageOptions: { parserOptions: { parser: tseslint.parser } } },\n"
                  "  { files: ['**/*.jsx'], ...react.configs.flat.recommended, settings: { react: { version: '18.3' } } },\n"
                  "  { files: code, ...unicorn.configs.recommended },\n"
                  "  { files: ['**/*.json'], ignores: ['package.json'], plugins: { json }, language: 'json/json', ...json.configs.recommended },\n"
                  "  ...markdown.configs.recommended,\n"
                  "  { files: ['**/*.css'], plugins: { css }, language: 'css/css', ...css.configs.recommended },\n"
                  "  ...yml.configs['flat/recommended'],\n"
                  "  ...jsonc.configs['flat/recommended-with-json'].map((c) => ({ files: ['package.json'], ...c })),\n"
                  "  { files: code, rules: { 'no-console': 'error' } },\n"
                  "];\n")
        rules = ("no-console", "@typescript-eslint/no-explicit-any", "vue/no-unused-vars", "react/jsx-key", "unicorn/filename-case",
                 "json/no-duplicate-keys", "markdown/no-invalid-label-refs", "css/no-empty-blocks", "yml/no-empty-key",
                 "jsonc/no-dupe-keys")
        files = {"src/a.ts": "export const a: number = 1;\n", "src/b.js": "export const b = 1;\n",
                 "src/c.vue": "<template><p>{{ c }}</p></template>\n<script setup lang=\"ts\">\nconst c = 1;\n</script>\n",
                 "src/d.jsx": "export const d = <p />;\n", "data.json": '{"a": 1}\n', "package.json": '{"name": "x"}\n',
                 "README.md": "# Doc\n", "s.css": "a { color: red; }\n", "ci.yml": "a: 1\n"}
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ORDINARY, rules=rules))
            self.assertEqual(code, 0, out)
            for i in range(1, len(rules) + 1):
                self.assertEqual(self.rule_lines(out, f"R-{i}"), [], out)


class TemplateDoctorLintPresetsTest(PresetEnforcer, unittest.TestCase):
    WHICH = "template"


class RepoDoctorLintPresetsTest(PresetEnforcer, unittest.TestCase):
    WHICH = "repo"


def load_tests(loader, tests, pattern):
    """Only this module's tests: PresetEnforcer inherits test_doctor_lint's, which run in their own module."""
    suite = unittest.TestSuite()
    for cls in (TemplateDoctorLintPresetsTest, RepoDoctorLintPresetsTest):
        for name in sorted(n for n in vars(PresetEnforcer) if n.startswith("test_")):
            suite.addTest(cls(name))
    return suite


if __name__ == "__main__":
    unittest.main()
