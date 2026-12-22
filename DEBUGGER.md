# ARTIN source debugger (v0.9.0)

Start a debug session:

```sh
artin debug examples/native_functions.artin
artin debug examples/native_functions.artin --breakpoint 13
```

The debugger pauses before the first executed statement. A preconfigured breakpoint is available after continuing. The source location and statement appear at the prompt.

| Command | Action |
|---|---|
| `step` / `s` / Enter | Execute until the next source statement, including function bodies. |
| `continue` / `c` | Run until the next matching breakpoint or program completion. |
| `break LINE` / `b LINE` | Break at a line in the current source file. |
| `break FILE LINE` | Break in another source file (quote paths containing spaces). Relative paths are relative to the entry file. |
| `delete LINE` or `delete FILE LINE` | Remove a breakpoint. |
| `breakpoints` | List active breakpoints. |
| `print NAME` / `p NAME` | Read a visible variable by name. Expressions are not evaluated. |
| `locals` | List visible bindings from the current lexical scope and its parents, excluding Python callables. |
| `where` | Display the current source location. |
| `list` | Display up to three surrounding source lines in either direction. |
| `quit` / `q` | End the session immediately. |

The debugger uses the full tree interpreter and respects its execution step quota. A line breakpoint can only stop at an executed statement; blank lines and comments do not trigger stops. Stepping into functions and source modules is supported. The debugger is read-only: no arbitrary expression evaluation, state mutation, step-over, call-stack browser, or native machine-code debugging yet. An exhausted input stream ends the session. Programs still use process permissions and may have external side effects.
