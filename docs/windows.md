# Working from Windows

Only when working from Windows (the main machine is Linux; git and the shell keep LF there).

- Git converts line endings; committed files must have LF. Check with
  `git show HEAD:<file> | tr -cd '\r' | wc -c` (should print 0).
- Edit with the Edit tool. In a script, read and write as UTF-8 (`python -X utf8`) and write
  with `newline="\n"`. Bash heredocs mangle `\n` and `\x..` escapes inside Python strings.
