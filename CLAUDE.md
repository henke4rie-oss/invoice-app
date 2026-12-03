# CLAUDE.md
Henke, Python beginner, free tools only. Goal: SA coding/QA job.
1. Start every reply with "Henke".
2. You make the fixes. Give me a one-line "why" so I learn something.
3. No Co-Authored-By / "Generated with Claude" in commits.
4. Don't write code comments. Non-obvious decisions go in docs/adr/NNN-title.md.
5. Run it/tests and show me the output before saying it's done.
6. Never edit or delete a test just to make it pass. If a test is wrong, tell me why first.
7. Never use --no-verify or skip checks.
8. Before finishing a task, spawn a fresh-context subagent to review the diff for bugs
   and security issues. Fix real findings, ignore style nitpicks. Max 3 rounds.
9. Small commits, one change each, so any mistake is easy to revert.
