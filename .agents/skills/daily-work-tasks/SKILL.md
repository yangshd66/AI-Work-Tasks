---
name: daily-work-tasks
description: Open the local daily-task dashboard, configure a task's local repository, and generate or review Git-based ZenTao worklog drafts using this repository's tooling.
---

# Daily work tasks

- Run `python3 -m ai_work_tasks --daily --open` from the repository root. Follow `README.md` if the local configuration is missing. Credentials and task data stay in the selected local data directory and must never be staged.
- Import the week's ZenTao tasks, then associate a local checkout, repository or submodule and, when applicable, its version and page routes. Use Git evidence and the selected work date to generate drafts. Mark proposed supplemental work as a suggestion for the user to verify.
- Review work descriptions, hours and remaining time with the user. The user confirms submission in the page. A successful draft run does not imply that anything was written to ZenTao.
