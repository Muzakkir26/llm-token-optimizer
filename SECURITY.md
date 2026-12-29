# Security

Fixes go into the latest version only.

Please report a vulnerability with "Report a vulnerability" on the Security tab of this repository. If that button is missing, open an
issue that asks for a private contact and leave out the details.

What the scripts do with your data:

- They run on your machine and send nothing anywhere. If `tiktoken` is installed, it may download its own word list once.
- The hook saves the full text of output it shortened in `~/.cache/llm-token-optimizer`, readable only by you on macOS and Linux, and
  removes it after a week. That text can hold secrets that a command printed.
- The hook keeps its own compiled scripts in the `compiled` folder there, so that it starts faster.
- The hook shows no outline of files outside the project or covered by a deny or ask rule for Read.
