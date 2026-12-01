+++
id = "HARN-033"
epic = "HARN"
title = "The lint enforcer counts a rule only on files of a language it runs on"
wave = 37
depends_on = ["HARN-002"]
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_doctor_lint.py", "tests/test_doctor_lint_presets.py", "scripts/unit_shard.py", "CHANGELOG.md", "backlog/stories/HARN-033-lint-enforcer-javascript-files.md"]
dimensions = ["logic", "security", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
Found by the coordinator's final cold breaker on HARN-002's pull request (MEDIUM, partly a regression of HARN-002):
the doctor counted a file as "on" for a rule whenever the file's resolved config set the rule at warn or error, even
when ESLint lints that file in a non-JS `language` (markdown/commonmark, json/json, css/css), where a JS rule never
runs. With a files-less `{ rules: { … } }` block and a non-JS language block, HARN-002's "off everywhere → error" and
"on only for config files → error" were bypassed: the markdown or JSON files read as coverage.

A rule counts on a file of a language it can run on. A rule that declares `meta.languages` (@eslint/json, @eslint/css,
eslint-plugin-markdown-preferences, eslint-plugin-unicorn) counts where it says, matched as ESLint 10.16's own
`doesRuleSupportLanguage` matches it: against the language name the config wrote (`@/js` read as `js/js`; when the
config can't say it, by every plugin key that holds the language object, JavaScript's too), `*` is any language, and `plugin/name` and `plugin/*`
(split at the last `/`) name the language's plugin by its registered key or its `meta.namespace` (JavaScript's host is
`plugins.js`, else the core). An undeclared core rule, or an undeclared rule of a plugin that provides no
languages (typescript-eslint, react), runs on JavaScript only: that is the found case. An undeclared rule of a plugin
that provides languages (@eslint/markdown, jsonc, yml, toml, html-eslint) counts on every file, as before HARN-033:
such rules run on other plugins' languages and on JS through a parser (breaker rounds 1 and 2). The plugin is named as
ESLint names it (`@scope/rule` and `@scope/plugin/rule` up to the last `/`, an unscoped id up to the first). A file
that doesn't count for a rule is neither on nor a hole for it. Without a `language` in the resolved config (ESLint 8,
early ESLint 9) every file counts, a core rule as a JavaScript rule. A JavaScript rule (a core rule, an undeclared rule of a plugin that provides no languages and is no JSON, YAML or
TOML plugin, on a file parsed as JavaScript, or one matched
through the JavaScript language) is on for a file only if the file is a script by its name's extension: .js .mjs .cjs
.jsx .ts .mts .cts .tsx, and .vue .svelte .astro (eslint-plugin-vue, -svelte and -astro run JavaScript rules on their
code); a processor's code block by its virtual name (`x.md/0.js`). JSON, YAML, TOML and the like that a parser lints as
JavaScript (eslint-plugin-jsonc's and -yml's presets, a parser recipe) never count as on for it, whatever language they
resolve to, and off or unset there they are still holes (the coordinator's final breaker at 55fc61d: a false pass).

Design notes (beyond the coordinator's option (P), accepted by the coordinator): the plain-text parsers
(`eslint-parser-plain`, antfu's `parser-plain`) are in the JavaScript-ish set, since antfu 4.19's README is linted by one
through a processor; a plugin owns a parser by identity or by meta.name, the plain-text parsers counting as one family,
since antfu ships its own plain parser for the CSS and HTML eslint-plugin-format formats; a processor alone no longer
makes a file count, only a processor the rule's own plugin exports (eslint-plugin-json's). On any file whose parser is
plain text, scripts too (antfu's astro formatter on .astro), a rule whose plugin doesn't own that parser, a core rule
too, counts only as a hole (breaker round 13); a processor of its plugin doesn't make it count there. Only where the
file's language is JavaScript (or there is none): another language (markdown/gfm, css/css) ignores the parser
(breaker round 14).

Known limitation (breaker rounds 15 and 16, the coordinator's call): format/prettier (eslint-plugin-format) and
similar undeclared plugin rules on files under a non-JavaScript language (markdown, css) read as not enabled, even
where they run; enforce formatting through a script-file rule or a ci: enforcer instead. (eslint-plugin-format 2 runs
there, 1.0–1.3.1 runs there and checks nothing; telling them apart would mean running the rule.)

Does NOT do: detect parsers (the script extensions are a fixed list: a script under any other extension, `.es6`, or
a JavaScript rule on only for such files, reads as not enabled: fail closed); count a JavaScript plugin's undeclared rule
(typescript-eslint, eslint-plugin-n, @stylistic, react, unicorn up to 60) on a file that is no script but parsed as
JavaScript or plain text (no parser, the default espree, or by meta.name jsonc-, yaml- or toml-eslint-parser,
typescript-eslint's, @babel/eslint-parser, hermes-eslint, a plain-text parser; a parser without a name on a .json,
.yml or .toml file): there it is a JavaScript rule, only a hole, so a token or stylistic plugin rule enforced only on
JSON or YAML files reads as an error (fail closed; the coordinator's final breaker at 787558e). Where the file's parser
or processor is the rule's own plugin's (by identity or meta.name: graphql-eslint's parser, eslint-plugin-format's
plain parser, eslint-plugin-json's processor), or another parser (@html-eslint's, markdownlint's, mdx's), it counts,
so a JavaScript plugin's rule on only for files such a parser lints reads as on, and a custom parser without a name
on a file that is no data file counts (known). eslint-plugin-jsonc's, -yml's, -toml's, -package-json's (package.json)
and -pnpm's (pnpm-workspace.yaml, package.json) undeclared rules (named by the plugin's `meta.name`) count only on their own plugin's extensions (.json .jsonc .json5,
.yml .yaml, .toml, and those file names), never on a script or another data plugin's files, where they never fire; a .vue file's <i18n>
block counts only as a hole (a jsonc rule on only for .vue files reads as not enabled: fail closed); with no parser
for its own files, such a rule on them still reads as on (no parser detection); with .eslintrc (ESLint 8: plugin names, no
plugin objects) a plugin's rule counts on every file; limit an undeclared rule of a language-providing plugin to the languages it really runs on (an
@eslint/markdown rule turned on by a files-less block still counts on JS files, where it never fires: as before
HARN-033); count an undeclared core or JS-plugin rule on a non-JS file a plugin makes it run on; doubt a rule's
declared `meta.languages`. ESLint 10.1 ignores the field; ESLint 10.16 (what `^10.11` resolves to) enforces it, refusing a
config that turns a rule on for a language it doesn't declare. So eslint-plugin-package-json's `/experimental` entry,
which writes `['json/json']` onto the main plugin's shared rule objects, makes the parser recipe's rules read as set for
no file under ESLint 10.1 (breaker round 3, recorded by the coordinator's call), and makes ESLint 10.16 itself refuse
that config (the doctor then says it couldn't resolve it). Known limitation (breaker round 5, the coordinator's
stopping rule): any remaining mismatch with ESLint's language matching fails closed, as a false error or "couldn't
resolve", never a pass: where the doctor would say a rule runs and ESLint says it doesn't, ESLint 10.16 refuses the
config itself. Known limitation (breaker round 4, LOW, fails closed): a rule set *off* on files
of a language it never runs on (eslint-plugin-jsonc's and yml's presets turn `no-unused-vars` and others off for their
files) is counted there too, so a rule otherwise scoped only to files that don't exist yet reads as an error, not the
"enabled for no file in the repository yet" warning (HARN-002's close gave the same error); the error's "set for N
files" counts those off settings too.

## User story
As someone whose project lints markdown or JSON beside its code, I want the doctor to count a JS rule only where
ESLint runs it, so that a rule off for all my code is not read as enforced because of my README.

## Acceptance criteria
```gherkin
Scenario: [S1] A core rule off for all JS files is an error, whatever other languages say
  Given a config with a markdown language block, a files-less block turning no-restricted-syntax on
    and a block turning it off for every JS file
  When the doctor checks the rule's lint enforcer
  Then it reports the rule as not enabled for any file ESLint lints

Scenario: [S2] A JSON file does not count as coverage for a JS rule
  Given a config with a json language block and a files-less block turning no-console on
    and no JS file but the config itself
  When the doctor checks the rule's lint enforcer
  Then it reports the rule as on only for the config files, an error
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| a rule's languages, per file | unit | tests/test_doctor_lint.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-033` trailer on the
completing commit, a cold breaker round recorded.

## Breaker rounds
- Round 1 · head 20dfb9f5e6920cd08d2e8e377090757dd745d47a · 2 findings (1 MEDIUM, 1 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (a regression of HARN-002): plugins that export languages also run their rules on JS files through
    a parser (eslint-plugin-jsonc 3.4.2, yml 3.10.1, toml 1.5.1, @html-eslint 0.69.0's own flat/recommended); the
    doctor skipped those files for their rules, so an enforced rule read as "enabled for no file yet" and one off for
    every file passed `--ci` as a warning instead of an error. A JavaScript file now counts for every rule; only a file
    of another language is limited to its plugin's rules. Probes: breaker33/probes/p_parser_recipe_dead.py,
    p_html_parser_recipe.py.
  - LOW, in scope: an unscoped rule id was split at its last `/` (`local/md/no-x` read as plugin `local/md`), where
    ESLint splits it at the first. Named as ESLint names it. Probe: p_unscoped_slash.py.
  - Held: an ordinary ESLint 10 config with @eslint/js, typescript-eslint 8.74, react, jsx-a11y, n, markdown, json, css,
    yml, html all healthy; the JS language's identity on ESLint 9.6, 9.7, 9.39 and 10.1; scoped ids; odd ids bounded;
    a processor and a language on one file; no project code in the judge, `--root`, `--brief`. Outside: the "N of M
    files" denominators still count files of other languages (cosmetic).
- Round 2 · head f7a0c4d23b0ae48e32037b6cda350f828137f984 · 2 findings (1 HIGH, 1 MEDIUM) · fixed in the commit that records this round, the markdown half of the MEDIUM recorded
  - HIGH, in scope (a regression of HARN-002): a rule can run on a language another plugin provides:
    eslint-plugin-markdown-preferences' recommended runs its rules on @eslint/markdown's `markdown/gfm`, its README recipe
    runs `markdown/*` rules on its own `extended-syntax`; the doctor counted a non-JS file only for a plugin providing
    that language, so a dead rule passed `--ci` as "enabled for no file yet" and a healthy recipe got a false warning.
    A rule's declared `meta.languages` now decides where it has one; an undeclared rule of a language-providing
    plugin counts everywhere, as before HARN-033; only an undeclared core or JS-plugin rule is held to JavaScript.
    Probes: breaker33b/probes/p_md_third_party_language.py, p_md_preferences_recipe.py.
  - MEDIUM, not a regression: a markdown or JSON rule counted on JS files, where it never fires. Fixed where the rule
    declares its languages (@eslint/json, @eslint/css: a JSON rule off for every .json file is an error); recorded for
    undeclared ones (@eslint/markdown: the story's "Does NOT do"). Probes: p_md_rule_on_js_only.py,
    p_json_rule_on_js_only.py.
  - Held: no project code in the judge, `--root`, `--brief`; throwing or Proxy `languages` bounded; ids split as ESLint
    does; the template projects (no `language`) unchanged; both copies identical. Outside: a 200000-entry `languages`
    map with 300 files took 46 s (the language name is now looked up once per language object).
- Round 3 · head 5076feb9dad18740f0bd8317f5c0560049fa6ef9 · 2 findings (1 MEDIUM, 1 LOW) · the MEDIUM fixed in the commit that records this round, the LOW recorded
  - MEDIUM, in scope (core; a regression of HARN-002's error in one variant): a rule set only on files of a language it
    never runs on (`no-console` only in a markdown block; on for `docs/**` and off for its markdown) was neither on nor
    a hole there, so it fell into "enabled for no file in the repository yet", exit 0. Such files are now counted per
    rule: a rule set anywhere is never a scope no file is in, and on for no file where it runs is an error ("…; it is
    set for N files of a language it never runs on"). Probes: breaker33c/probes/p_on_only_in_wrong_language.py,
    p_regress_error_to_warning.py.
  - LOW, recorded (plugin-language heuristics, the coordinator's call): ESLint 10.1 doesn't enforce `meta.languages`;
    eslint-plugin-package-json's `/experimental` entry writes it onto the main plugin's shared rule objects, so its
    parser recipe's rules read as set for no file. In "Does NOT do". Probe: p_package_json.py.
  - Held: both copies identical; ids split as ESLint does; odd declarations and languages bounded; unicorn declares
    `js/js`, typescript-eslint, vue, svelte, mdx, import-x, react, jsx-a11y and n declare nothing and provide no
    languages; jsonc, yml, toml and html-eslint count everywhere; the template projects unchanged; no project code in the
    judge, `--root`, `--brief`.
  - Past the cap: round 4 run by the coordinator's call (2026-11-30)
- Round 4 · head 2e316278bd4aaeedb7f2258bdb9425f29c140530 · 1 finding (LOW) · recorded as a known limitation (the coordinator's ruling: LOW only, record and close)
  - LOW, fails closed (a false error, not a pass; the same as HARN-002's close): jsonc's and yml's flat/recommended turn
    core rules off for their JSON and YAML files, and round 3 counts a rule set off where it never runs, so a rule on only
    for `src/**/*.ts` with no .ts file yet reads as an error instead of the future-scope warning. Its fix would need the
    future-scope check to see files of other languages too. In "Does NOT do". Probe:
    breaker33d/probes/p_future_scope_jsonc_preset.py.
  - Held: no core rule declares `meta.languages` (core rules are held to JavaScript); odd ids bounded; both copies
    identical; a rule on for JS and off in md/json/yml still healthy; HARN-002's S1, S2, S3, bounds and no project code in
    the judge, `--root`, `--brief` (the 158 tests pass).
  - After the close, the coordinator's final cold breaker at a719cf51f6c57ef7b9177c665b516266bc9797d9 (PR #48) found a
    blocking MEDIUM, a regression against main: a rule declaring `meta.languages: ["*"]` (eslint-plugin-unicorn 80's
    filename-case, no-abusive-eslint-disable, prefer-https, comment-content, no-leading-empty-lines) read as running
    nowhere, a false error; and a LOW: a language plugin registered under another name (@eslint/json as `j`) didn't
    match by its `meta.namespace`. Both fixed as ESLint 10.16's `doesRuleSupportLanguage` matches; the premise "ESLint
    never enforces meta.languages" corrected (10.16 does).
  - Past the cap: round 5 run by the coordinator's call (2026-11-30), narrow, on the language matching
- Round 5 · head 57149faad794989a240558d954883ba7f4721869 · 3 findings (1 MEDIUM, 2 LOW) · fixed in the commit that records this round
  - MEDIUM, a false error with real packages: ESLint matches the language name the config wrote; the doctor named it by
    the first plugin key holding the language object, so with html-eslint registered as `@html-eslint` (its preset) and
    as `html` (`language: 'html/html'`), unicorn's text-encoding-identifier-case (`['js/js','css/css','html/html']`) read
    as dead. The doctor reads the written name (`config.toJSON().language`, `@/` as `js/`), the identity lookup only as a
    fallback. Probes: breaker33e/probes/p_html_two_keys_unicorn.py, p_language_two_keys.py.
  - LOW, a false error: a language name and a declared entry were split at the first `/`, ESLint splits at the last
    (`@acme/lang/foo`). Split at the last. Probe: p_scoped_subkey_language.py.
  - LOW, a false error (contrived): for JavaScript, ESLint takes the alias host from `plugins.js` before the core. The
    same now. Probe: p_js_key_namespace.py.
  - Held: `*`, exact names, `plugin/*`, namespace aliases, `@/js`, a language plugin without meta, a rule from another
    plugin, empty or non-string namespaces all agree with ESLint 10.16; no false pass is possible here (ESLint refuses
    the config where the doctor would say a rule runs and it doesn't); no project code in `--brief` or `--root`; no
    traceback, hang or network.
  - Round 5 is the last round (coordinator's call, past the cap): findings converge and all fail closed; remaining
    matching edges are known limitations. (Superseded: the ledger's RISKY_AFTER_CLOSE needed round 6.)
  - Past the cap: round 6 run by the coordinator's call (2026-11-30): the ledger's RISKY_AFTER_CLOSE needs a round
    recorded after round 5's fixes; narrow, on HARN-033's contract as stated
- Round 6 · head e7082f2ab99b02e2dc4625996b7ce14a32a0ace8 · 1 finding (LOW) · fixed in the commit that records this round
  - LOW, a false error (contrived, no real package found): ESLint's `toJSON` throws on a processor without `meta` or
    a function in `languageOptions`, so the written language name was lost and the identity lookup named the language
    by the first plugin key holding it: round 5's two-keys case came back. Without a written name the doctor now
    accepts a match under every key holding the language object (no false pass: ESLint 10.16 refuses a config
    enabling a rule on a language it doesn't support). Probe: breaker33f/probes/p_tojson_fallback.py.
  - Held: an ordinary setup (@eslint/js, typescript-eslint, unicorn 80, @eslint/json, @eslint/markdown, @eslint/css)
    passes, where main gave 4 false errors; round 5's fixes and the 12-shape matrix agree with ESLint 10.16; a
    cyclic `parserOptions.programs` is caught; no project code in `--root` or `--brief`; both copies identical.
  - Past the cap: round 7 run by the coordinator's call (2026-11-30), narrow, on round 6's fix
- Round 7 · head 4c6b5b0e1352903f2f2cb00aef98a93cb9e8a544 · 1 finding (LOW) · fixed in the commit that records this round
  - LOW, a false error (contrived, no real package registers JavaScript under another key): without a written name,
    JavaScript was named only `js/js`, so JS registered as `myjs` (`language: 'myjs/js'`) with a processor without
    meta read a rule declaring `['myjs/js']` as dead. JavaScript is now named by `js/js` and every key holding it.
    Probe: breaker33g/probes/p_js_other_key_tojson.py.
  - Also fixed (seen outside the round's scope, fails closed): the name lookup now reads every plugin's `languages`,
    so a later plugin's throwing getter, which ESLint never reads, made the config "couldn't resolve"; it is skipped.
    Probe: p_later_plugin_throwing_languages.py.
  - Held: no false pass from the wider match (ESLint 10.16 refuses the config where it would matter; under 10.1 the
    rule really runs on those files); rules set off count as holes; no crash; the ordinary setup passes where main
    gave 4 false errors; both copies identical.
  - Past the cap: round 8 run by the coordinator's call (2026-11-30), narrow, on rounds 6 and 7; a contrived
    fail-closed false error (no real published package) is the documented limitation, a note, not a finding
- Round 8 · head 4cd01c7174faf68026e4180b5ab778c9d264cef1 · clean
  - Notes, known limitation (contrived, fail closed, no real published package; probes in breaker33h/probes/):
    (1) the language-name cache is keyed by the language object only, so when toJSON throws on two configs that
    register it under different keys, the second reuses the first's names and a rule declaring the other key reads as
    dead (p_name_cache_across_plugin_sets.py; main passed it); (2) the round-7 skip of a throwing `languages` getter
    covers the name lookup only: that plugin's own undeclared rule still reads the getter, and the config reads as
    "couldn't resolve" (p_own_plugin_throwing_languages.py; main passed it); (3) the 50-name cap can drop the written
    key when toJSON throws and it is the 51st key holding the language (p_fifty_key_cap.py).
  - Held: eslint-plugin-svelte 3.24's recipe with a `warningFilter` function (toJSON throws on .svelte files) beside
    unicorn 80, @eslint/markdown and markdown-preferences passes and agrees with `eslint .`, where main gave five false
    errors; the ordinary setup passes, where main gave four; no false pass (ESLint 10.16 validates every enabled rule's
    languages against the written name even when toJSON throws; under 10.1 the wider names hold the same language
    object); no project code in `--brief` or `--root`; matching agrees with ESLint 10.16's source; both copies identical.
  - After the close, the coordinator's final cold breaker at 55fc61d446b724251eb36bbdb6d16a72d5a2f9a4 (PR #48) found a
    blocking MEDIUM, a false pass and a regression against main: a file whose resolved language is `js/js` counted as
    JavaScript coverage, so .json and .yml that eslint-plugin-jsonc 2.21 and -yml 1.19 (or a hand-written parser recipe)
    lint as JavaScript made a core rule off for every script read as on (ESLint 10.16 and 9.39). Fixed: a JavaScript
    rule is on only for a script by its extension (the coordinator's allowlist), off or unset elsewhere still a hole.
    Its two notes (the own-property rule lookup, huge `meta.languages` arrays: contrived, fail closed) go to the backlog.
  - Past the cap: round 9 run by the coordinator's call (2026-11-30), narrow: the script allowlist, the parser-based
    false pass, no false error on real setups
- Round 9 · head 103f09e3d25f36d6da595e3cdaa0e8a33d64da6b · 2 findings (2 LOW) · fixed in the commit that records this round
  - LOW, a false warning on a real setup (made worse by 103f09e): with @eslint/markdown 7.5's processor and jsonc's
    and yml's presets, a README's json and yaml fences are linted as JavaScript with a core rule on, yet were not
    counted as blocks linted with it, so the README read as "on for files whose code blocks a processor lints without
    it". A block linted with the rule on now counts as such, wherever the rule counts. Probes:
    breaker33i/probes/p_md_json_block_replaced*.py.
  - LOW, a false pass (in main too): eslint-plugin-jsonc 2.21's and -yml 1.19's rules turned on by a files-less block
    with no parser for their files ran only on scripts, where they never fire, and read as enforced. Their undeclared
    rules (the plugin's `meta.name`: jsonc, yml, toml) no longer count on a script. Probe: p_jsonc_rule_on_scripts_only.py.
  - Notes, known limitation: jsonc 2's and yml 1's presets turn core rules off for their files, which read as holes
    (a warning, fail closed, the coordinator's off-is-a-hole ruling; p_jsonc_preset_off_hole.py).
  - Held: the parser false pass closed under ESLint 9.5 (no language) and 8.57 (.eslintrc); `.svelte.js`, virtual block
    names and string-block processors judged right; typescript-eslint 8.74, eslint-plugin-astro 3.2, vue 10.13, react
    7.37, unicorn 80, @eslint/markdown 9, jsonc 3.4, yml 3.10, toml 1.5 and svelte 3.24 agree with ESLint; the template's
    config unaffected; no project code in `--brief` or `--root`; both copies identical.
  - Past the cap: round 10 run by the coordinator's call (2026-11-30), narrow, on round 9's fixes
- Round 10 · head 4efa46110b1cca998ce72b2e4302e7264cb40306 · 2 findings (2 LOW) · fixed in the commit that records this round
  - LOW, a false pass (in 55fc61d and main too): yml's and toml's rules turned on files-less beside jsonc's preset, with
    no parser for their files, counted on the .json jsonc parses, where they never fire. A JSON, YAML or TOML plugin's
    rule now counts only on its own plugin's extensions. Probe: breaker33j/probes/p_data_rule_on_other_data_files.py.
  - LOW, a regression against 55fc61d: round 9 counted those rules nowhere on .vue, so a jsonc or yml rule off for
    some .vue files (whose <i18n> blocks they lint) lost its warning. .vue now counts as a hole for them. Probes:
    p_jsonc_off_for_vue_i18n.py, p_yml_off_for_vue_i18n.py.
  - Notes, known limitation: a data rule with no parser for its own files reads as on there (no parser detection, in
    main too; p_data_rule_no_parser.py); preset off settings read as holes, as the coordinator ruled (p_real_md_data*.py);
    a `vue-custom-block/*` rule on only for .vue reads as not enabled (fail closed, no probe).
  - Held: round 9's fixes under ESLint 10.16 and 9.5; svelte, astro, typescript-eslint (`.svelte.ts` too), vue with
    @intlify/eslint-plugin-vue-i18n 4.5, eslint-plugin-json 4 and the template's own config read healthy; no crash, no
    project code in `--brief` or `--root`; both copies identical.
  - Past the cap: round 11 run by the coordinator's call (2026-11-30), narrow, on round 10's fixes; a pre-existing LOW,
    a contrived fail-closed edge or a documented item is a note, not a finding
- Round 11 · head 8322130aa91a5b9c23fa6a242ccc93dacd800ee3 · clean
  - Notes (probes in breaker33k/probes/): (1) jsonc 3's, yml 3's and toml 1's undeclared rules still count on scripts
    (a plugin that provides languages counts everywhere: "Does NOT do"; as at 55fc61d; p01_mix_jsonc3_yml1_toml012_md.py);
    (2) yml 1.19's preset with a files-less yml rule and no YAML file yet reads as an error, not "no file yet" (round
    9's; fails closed, the rule lints nothing; round 3's rule; a Keelokit project always has YAML; p02_yml_preset_no_yaml_yet.py);
    (3) jsonc 2.0 and yml 1.0 have no `meta`, so their rules count on scripts again (pre-flat-config, as main); (4) a data
    rule off for a file of another extension (`.babelrc`, `X.JSON`) is no hole (contrived); (5) a json fence with the rule
    on hides "a processor lints without it" for a README whose js fence leaves the rule unset (a warning, as 55fc61d).
  - Held: jsonc 3 beside yml 1.19 and toml 0.12 with markdown's processor agrees with ESLint, and yml's and toml's
    rules off for all their files are now errors (55fc61d passed them); round 10's fixes; markdown with jsonc/yml/toml
    2/1/0.12 and 3/3/1, vue 10 with i18n blocks and vue-i18n, svelte, astro, typescript-eslint, eslint-plugin-json 4
    and the template's config show no new false error; no project code in `--brief` or `--root`; odd `meta.name`
    values fall through; every flat-config release of jsonc, yml and toml sets `meta.name`; both copies identical.
  - After the close, the coordinator's final cold breaker at 787558e5a388de68452081c2c40a4fa8ba3469d8 (PR #48)
    reproduced the documented gap as a real false pass, a regression against main hitting the template's own enforcer:
    a JavaScript plugin's undeclared rule (`@typescript-eslint/no-explicit-any`; @antfu/eslint-config 4.19's
    `node/prefer-global/process`, `style/semi`, `unicorn/prefer-node-protocol`) off for every script read as on
    through the JSON, YAML and TOML that jsonc 2, yml 1 and toml 0 lint as JavaScript. Fixed: such a rule is a
    JavaScript rule, on only for scripts (plugins that aren't jsonc, yml or toml by `meta.name`).
  - Past the cap: round 12 run by the coordinator's call (2026-11-30), narrow: undeclared plugin rules on files that
    are no script, no false error on real presets
- Round 12 · head 24b3a768740f7ab743147fee7dfb0c1ef4e312cf · 2 findings (2 MEDIUM) · fixed in the commit that records this round
  - MEDIUM, false errors on real setups (regressions against 787558e, and against main where written inline): plugins
    that provide no languages but lint their own files through their own parser or processor read as not enabled
    there: @graphql-eslint 4.4, eslint-plugin-markdownlint 0.9, @html-eslint 0.35, eslint-plugin-package-json 0.56,
    eslint-plugin-json 4, eslint-plugin-mdx 3.6. Probes: breaker33l/probes/p01–p04, p07, p08.
  - MEDIUM, the same on @antfu/eslint-config 10.0: its pnpm rules (eslint-plugin-pnpm on pnpm-workspace.yaml through
    yaml-eslint-parser) and `format/prettier` (its plain parser on CSS and HTML). Probes: p05, p06.
  - Fixed by the coordinator's option (P) with two tightenings: such a rule is a JavaScript rule only where the file
    is parsed as JavaScript or plain text (a short list by meta.name; a parser without a name on a data file); a parser
    or processor of the rule's own plugin (by identity, or by meta.name, plain-text parsers as one family) counts;
    eslint-plugin-package-json and -pnpm join the data plugins, held to their own files. The doctor's "no package
    manager in a message" test skips LINT_SCRIPT, the program node runs (its plugin table names eslint-plugin-pnpm).
  - Notes: antfu 10's `pnpm/json-*` rules under `language: jsonc/x` read as running nowhere (as at 787558e: an
    undeclared rule on a non-JavaScript language); graphql 4.4, eslint-plugin-json 4 and markdownlint 0.9 crash under
    ESLint 10 itself.
  - Past the cap: round 13 run by the coordinator's call (2026-11-30), narrow: the ownership check, the
    JavaScript-ish parser list and its two tightenings, no false error on real presets
- Round 13 · head 4fdf31421396c8a9ef742ac068a89bb9926b0434 · 1 finding (MEDIUM) · fixed in the commit that records this round
  - MEDIUM, a false pass on a real preset (not a regression: 787558e had it): @antfu/eslint-config 4.19 and 10.0 with
    `astro: true` and its astro formatter lint .astro with `parser-plain`, where no astro, TypeScript or core rule
    fires, yet .astro counted as a script. A file parsed as plain text now counts only as a hole for a rule whose
    plugin doesn't own the parser (a processor of the plugin doesn't count). Probe: breaker33m/probes/f1_antfu_astro_formatter_plain.py.
  - The doctor's "no package manager in a message" test scans LINT_SCRIPT again (the coordinator's correction),
    exempting only the identifiers the lint program matches on: 'eslint-plugin-pnpm', 'pnpm-workspace.yaml'.
  - Notes, documented residuals: any-eslint-parser 1.0.1 has no meta (a JS-plugin rule on CSS or Markdown under it reads
    as on; n2_any_eslint_parser.py); a `pnpm/yaml-*` rule on package.json counts; without a language (ESLint 8.57 flat,
    9.0–9.6) the default espree is not found by identity, so a JS-plugin rule counts on a file that is neither a script
    nor data; antfu 10's `pnpm/json-*` under `jsonc/x` reads as running nowhere (as at 787558e).
  - Held: round 12's eight cases agree with ESLint; of about 60 plugins only graphql-eslint and eslint-plugin-format
    export a parser, and the processors matched by identity belong to plugins whose rules fire there; antfu 4.19 and 10
    with vue, react, svelte, astro, ts, markdown, pnpm and formatters match 787558e; the coordinator's 787558e false
    pass stays closed (five variants); an ordinary mix (ts, vue, svelte, astro, eslint-plugin-html, vue-i18n, @stylistic,
    n, unicorn 56) and the template's config are healthy; no project code outside the own copy; no crash.
  - Past the cap: round 14 run by the coordinator's call (2026-11-30), narrow: the plain-parser rule on every file and
    its ownership check, the test_CPY_1 exemption, no false error on real presets
- Round 14 · head f17874d309634a8b379718b362ef420999d6b212 · 1 finding (HIGH) · fixed in the commit that records this round
  - HIGH, a false error on a real preset (a regression against 787558e, and against main with a user's rule):
    @antfu/eslint-config 10.0 with `formatters: true` or `formatters.markdown` puts `parser-plain` on .md, whose
    `markdown/gfm` language ignores the parser, so `markdown/*` rules fire there yet read as dead. The plain-parser
    rule now applies only under the JavaScript language (or none). Probes: breaker33n/probes/q1_antfu_markdown_formatter.py,
    q2_antfu_markdown_preset_only.py.
  - Notes: antfu 4.19 lints .md as JavaScript under `parser-plain`, where markdown's rules don't fire: its error is right
    (787558e and main passed it; q4_antfu4_markdown_formatter.py). @eslint/css with antfu 10's `formatters.css` likely
    had the same cause (covered by the same fix), but no config that ESLint itself runs was found (antfu's core rules
    crash on the css language; q3_antfu_css_formatter_eslint_css.py), so it has no test.
  - Held: test_CPY_1 scans LINT_SCRIPT apart from the two names; ownership by parser only as described; html-eslint 0.35
    and graphql-eslint as user blocks override antfu's plain parser; no crash.
  - Past the cap: round 15 run by the coordinator's call (2026-11-30): a false pass or false error on a real published
    preset, a crash, or project code outside the own copy; anything contrived is a note
- Round 15 · head be8892d68bb899cff3a4d2937c87d334b6fe4375 · 1 finding (MEDIUM) · fixed in the commit that records this round
  - MEDIUM, a false error on a real setup (not from round 14: 787558e had it; against main a regression in the
    @eslint/css case): eslint-plugin-format 2.0.1's `format/prettier` on .md (markdown/gfm, @antfu/eslint-config 10.0's
    `formatters: true`) and on .css beside @eslint/css 0.14 (css/css) read as dead, though ESLint runs it there under the
    plugin's own plain parser. Such a rule now counts under another language where its plugin owns the file's parser.
    Probes: breaker33o/probes/r1_antfu10_format_prettier_md.py, r3_css_and_format.py.
  - Notes: @html-eslint 0.69's `html/html` language beside antfu 10's formatters crashes `eslint .` itself (no config
    anyone runs; r2_antfu10_html_eslint_language.py); a rule on but dead on a plain-parsed file is neither on nor a hole,
    so it isn't named in "turned off for N files" (designed); jsonc 3's `jsonc/x` ignores languageOptions.parser too, so
    skipping the plain-parser rule under other languages opens no false pass.
  - Held: antfu 10 with formatters, vue, svelte, astro, react, markdown, json and yaml on 13 rules (every error a rule
    really off, every rule ESLint reports healthy; r5_antfu10_wide.py); markdown's rules under antfu's plain parser now
    count; no crash; no project code in `--brief` or the plugin's `--root`.
  - Past the cap: round 16 run by the coordinator's call (2026-12-01): a false pass or false error on a real published
    preset, a crash, or project code outside the own copy; anything contrived is a note
- Round 16 · head e33e959f48f8bccd7cc6dc99487646e7e4592e8f · 1 finding (MEDIUM) · fixed in the commit that records this round
  - MEDIUM, a false pass on a real setup (caused by round 15's fix): eslint-plugin-format 1.0.0–1.3.1 listens on
    `Program` only, so under markdown/gfm (root `root`) and css/css (`StyleSheet`) it runs and checks nothing; with
    @antfu/eslint-config 10.0's `formatters: true` on ESLint 9.39, or format 1.3.1's own recipe beside @eslint/css 0.14,
    round 15 counted it as on (787558e and main errored on the antfu case). The coordinator's call (option B): round
    15's counting reverted; such rules read as not enabled under a non-JavaScript language, a documented limitation.
    Probes: breaker33p/probes/s1_format13_md_css.py, s2_format13_eslint9.py.
  - Notes: markdown/gfm ignores the parser, so a hand-written @eslint/markdown + format 2 config without parserPlain
    read as an error at 787558e too (contrived; n1_markdown_format_no_parser.py); antfu 6.7/7.0 lint .md as JavaScript
    through a processor.
  - Held: round 15's cases at its head; no project code in `--brief`, the plugin's `--root` or the
    .git/keelokit-judge judge (t1_no_project_code.py); no crash.
  - Past the cap: round 17 run by the coordinator's call (2026-12-01): a false pass, a false error on a real preset
    outside the documented limits, a crash, or project code outside the own copy
- Round 17 · head 2960a32b132ab0c94ecf6ec9057c435883d96e87 · clean
  - Notes (documented): format/prettier (eslint-plugin-format 2.0.1) on .md and .css under a non-JavaScript language
    reads as not enabled (the round-16 limitation; main passed the @eslint/css case); antfu 10's `pnpm/json-valid-catalog`
    under `jsonc/x` reads as running nowhere (as at 787558e; "similar undeclared plugin rules"); a JS-plugin rule on files
    graphql-eslint's, @html-eslint's, mdx's or angular-eslint's parser lints counts as on (the "any other parser"
    residual; no real preset turns one on only there); unicorn's `*` rules count only as holes on plain-parsed files
    (a warning at most).
  - Held: the revert is complete (ownsParsing used only under JavaScript; round 13's plain-parser error and round 14's
    markdown/gfm health hold); a mutation sweep over antfu 10 (format 2.0.1), antfu 4.19 (format 1.5) and antfu 10 with
    format 1.3.1, 28 rules each turned off for every script, makes every JavaScript, core and JS-plugin rule an error
    and keeps only rules that really run on non-script files (markdown on .md, jsonc/yaml/toml on their files, pnpm on
    pnpm-workspace.yaml, format on plain-parsed .css and .html; breaker33q/probes/m1_antfu_mutation.py); round 12's
    plugins, package-json 1.14 with pnpm 1.9, the ordinary mix, vue-i18n and the template's config unchanged; the
    787558e false pass closed; no project code in `--brief`, the plugin's `--root` or the judge; no traceback; both copies
    identical.
