# Pod 2: Requirements

**You build:** `RequirementStore` (see `contract.py`). No API has these rules, so this is careful manual work.

**Tasks:** read the major and program pages (CS major, Honors, Scholars, FIRE, ACES); write each rule as a
`Requirement` using `all_of`, `any_of`, `n_of`, `credits_of` or `text`; attach the source URL to every rule.
Anything you can't encode becomes a `text` rule, which counts as unverified. Mark `verified` only after a
second person checks the rule against its page, and record `verified_on`.

**Decide with Pod 4:** whether one course can count toward two requirements. Default: only if the source page says so.

**Start from:** `fixtures/requirements.json`.

**Done when:** a real student's four-year plan passes your rules, and every rule has a source.
