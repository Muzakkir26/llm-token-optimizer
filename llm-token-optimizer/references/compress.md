# Choosing a compress.py level

The default is level 2.

| Level | Prose | Logs and command output |
|---|---|---|
| 1 | Whitespace, repeated lines, code comments (directives such as `noqa` stay) | Colour codes, exact repeats, progress bars that were drawn over |
| 2 | Adds filler, email closings, standard disclaimers. Contact details stay | Adds runs of lines that differ only in numbers. Lines that look like errors or warnings stay |
| 3 | Keeps about half the sentences | Keeps lines that look like errors or warnings, nearby lines and stack traces, plus the start and end |

- Code and data files get level 1 whatever you ask for.
- Level 3 loses content. Use it for background reading, never for contracts, specs, instructions or anything you will quote.
- Log level 3 finds trouble by its wording. If the cause is not in the result, search the full log.
- If you only need to know what failed, use log level 3. Level 2 saves little unless the output repeats itself.
- Log level 2 hides the middle of a run. If you are comparing the numbers in it, such as timings, use level 1.
- A pipe hides the command's exit code. When success matters, put `set -o pipefail;` in front.
- `compress.py` prints the whole result. To read a file yourself, `skim.py` costs less.
- Never write compressed text back over the source file.
