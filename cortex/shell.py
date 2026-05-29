"""
Interactive Cortex terminal — run bare ``cortex`` to enter.

Prompt is always:  cortex /absolute/path/to/cwd>
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

# Plain stdout/stderr — full terminal feel (no Rich panels)
_PROMPT_CYAN = "\033[36m"
_PROMPT_RESET = "\033[0m"
_ERR = "\033[31m"
_OK = "\033[32m"
_DIM = "\033[2m"
_WARN = "\033[33m"


def _out(msg: str = "", *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    print(msg, file=stream, flush=True)


def _prompt_path(cwd: Path) -> str:
    return str(cwd.resolve())


class CortexShell:
    def __init__(self, cfg, config_path: str | None = None):
        self.cfg = cfg
        self._config_opt = config_path
        self.cwd = Path(cfg.repo_path).resolve()
        os.chdir(self.cwd)

    def prompt(self) -> str:
        return f"{_PROMPT_CYAN}cortex {_prompt_path(self.cwd)}>{_PROMPT_RESET} "

    def run(self) -> None:
        _out(f"{_DIM}Cortex terminal — help, exit, ls, cd, status, start, reindex, …{_PROMPT_RESET}")
        _out(f"{_DIM}Project: {self.cfg.project_name}  repo: {self.cfg.repo_path}{_PROMPT_RESET}")
        _out()

        while True:
            try:
                line = input(self.prompt()).strip()
            except EOFError:
                _out()
                break
            except KeyboardInterrupt:
                _out("^C")
                continue

            if not line:
                continue
            if self._dispatch(line):
                break

        _out(f"{_DIM}bye{_PROMPT_RESET}")

    def _dispatch(self, line: str) -> bool:
        """Returns True to exit shell."""
        if line.startswith("!"):
            return self._run_system(line[1:].strip())

        try:
            parts = shlex.split(line)
        except ValueError as e:
            _out(f"{_ERR}{e}{_PROMPT_RESET}", err=True)
            return False
        if not parts:
            return False

        cmd = parts[0].lower()
        arg = " ".join(parts[1:])
        args = parts[1:]

        handlers = {
            "help": lambda: self._help(),
            "?": lambda: self._help(),
            "h": lambda: self._help(),
            "exit": lambda: True,
            "quit": lambda: True,
            "q": lambda: True,
            "pwd": lambda: _out(str(self.cwd)),
            "cd": lambda: self._cd(arg),
            "ls": lambda: self._ls(arg),
            "ll": lambda: self._ls(f"-l {arg}" if arg else "-l"),
            "cat": lambda: self._cat(arg),
            "mkdir": lambda: self._mkdir(arg),
            "rm": lambda: self._rm(arg),
            "mv": lambda: self._mv(args),
            "cp": lambda: self._cp(args),
            "clear": lambda: self._clear(),
            "cls": lambda: self._clear(),
            "status": lambda: self._status(),
            "start": lambda: self._start(),
            "stop": lambda: self._stop(),
            "restart": lambda: self._restart(),
            "reindex": lambda: self._reindex(arg),
            "find": lambda: self._find(arg),
            "find-symbol": lambda: self._find(arg),
            "usages": lambda: self._usages(arg),
            "find-usages": lambda: self._usages(arg),
            "metadata": lambda: self._metadata(arg),
            "get-metadata": lambda: self._metadata(arg),
            "issues": lambda: self._issues(arg),
            "deps": lambda: self._deps(arg),
            "find-dependencies": lambda: self._deps(arg),
            "context": lambda: self._context(arg),
            "project-context": lambda: self._context(arg),
            "dashboard": lambda: self._dashboard(),
            "skills": lambda: self._skills(),
            "init": lambda: self._init(arg),
        }

        fn = handlers.get(cmd)
        if fn is None:
            _out(f"{_ERR}unknown command:{_PROMPT_RESET} {cmd}  (type help)")
            return False

        result = fn()
        return result is True

    def _run_system(self, cmd: str) -> bool:
        if not cmd:
            _out(f"{_ERR}usage:{_PROMPT_RESET} !<shell command>", err=True)
            return False
        subprocess.run(cmd, shell=True, cwd=self.cwd)
        return False

    def _help(self) -> None:
        _out(
            """
Filesystem:
  ls [path]     list (-a all, -l long)     ll     same as ls -l
  cd [path]     change directory           pwd    print cwd
  cat <file>    print file                 mkdir  rm  mv  cp
  clear         clear screen               !cmd   run shell command

Cortex:
  status        daemon + index stats       start / stop / restart
  reindex       reindex (--workers N --with-skills --full)
  find <name>   find symbol                usages <name>
  metadata <p>  file metadata              issues [path]
  deps <path>   dependencies               context [budget]
  dashboard     open web UI                skills   init

exit | quit | q   leave terminal
"""
        )

    def _resolve(self, rel: str) -> Path:
        p = Path(rel)
        return p.resolve() if p.is_absolute() else (self.cwd / p).resolve()

    def _cd(self, arg: str) -> None:
        parts = shlex.split(arg) if arg.strip() else []
        target = parts[0] if parts else str(self.cfg.repo_path)
        new = self._resolve(target)
        if not new.is_dir():
            _out(f"{_ERR}not a directory:{_PROMPT_RESET} {new}", err=True)
            return
        self.cwd = new
        os.chdir(new)

    def _ls(self, arg: str) -> None:
        parts = shlex.split(arg) if arg.strip() else []
        show_all = "-a" in parts or "--all" in parts
        long_fmt = "-l" in parts or "--long" in parts
        paths = [p for p in parts if not p.startswith("-")]
        target = self.cwd / paths[0] if paths else self.cwd
        if not target.exists():
            _out(f"{_ERR}not found:{_PROMPT_RESET} {target}", err=True)
            return
        if target.is_file():
            self._print_ls_entry(target, long_fmt)
            return
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        if not show_all:
            entries = [e for e in entries if not e.name.startswith(".")]
        for e in entries:
            self._print_ls_entry(e, long_fmt)

    def _print_ls_entry(self, path: Path, long_fmt: bool) -> None:
        if long_fmt:
            kind = "d" if path.is_dir() else "-"
            size = path.stat().st_size if path.is_file() else 0
            _out(f"{kind} {size:>8}  {path.name}{'/' if path.is_dir() else ''}")
        else:
            _out(f"{path.name}{'/' if path.is_dir() else ''}")

    def _cat(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} cat <file>", err=True)
            return
        path = self._resolve(arg)
        if not path.is_file():
            _out(f"{_ERR}not a file:{_PROMPT_RESET} {path}", err=True)
            return
        if path.stat().st_size > 200_000:
            _out(f"{_ERR}file too large (>200KB){_PROMPT_RESET}", err=True)
            return
        text = path.read_text(encoding="utf-8", errors="replace")
        sys.stdout.write(text)
        if text and not text.endswith("\n"):
            _out()

    def _mkdir(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} mkdir <dir>", err=True)
            return
        path = self._resolve(arg)
        path.mkdir(parents=True, exist_ok=True)
        _out(f"{_OK}created{_PROMPT_RESET} {path}")

    def _rm(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} rm <path>", err=True)
            return
        path = self._resolve(arg)
        if not path.exists():
            _out(f"{_ERR}not found:{_PROMPT_RESET} {path}", err=True)
            return
        if path.is_dir():
            try:
                path.rmdir()
            except OSError as e:
                _out(f"{_ERR}{e}{_PROMPT_RESET}", err=True)
            return
        path.unlink()

    def _mv(self, args: list[str]) -> None:
        if len(args) != 2:
            _out(f"{_ERR}usage:{_PROMPT_RESET} mv <src> <dst>", err=True)
            return
        shutil.move(str(self._resolve(args[0])), str(self._resolve(args[1])))

    def _cp(self, args: list[str]) -> None:
        if len(args) != 2:
            _out(f"{_ERR}usage:{_PROMPT_RESET} cp <src> <dst>", err=True)
            return
        src, dst = self._resolve(args[0]), self._resolve(args[1])
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)

    def _clear(self) -> None:
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()

    def _api_base(self) -> str | None:
        import httpx

        preferred = self.cfg.daemon.port
        for port in range(preferred, preferred + 20):
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/api/status", timeout=1.5)
                if r.status_code == 200 and "project_name" in r.json():
                    return f"http://127.0.0.1:{port}"
            except Exception:
                continue
        return None

    def _daemon_running(self) -> bool:
        from core.daemon.pid import PidFile

        return PidFile(self.cfg.daemon.pid_file).is_running()

    def _status(self) -> None:
        base = self._api_base()
        if base:
            import httpx

            try:
                d = httpx.get(f"{base}/api/status", timeout=3).json()
            except Exception as e:
                _out(f"{_WARN}HTTP error:{_PROMPT_RESET} {e}", err=True)
                return
            port = d.get("port", self.cfg.daemon.port)
            _out(f"{_OK}● running{_PROMPT_RESET}  {base}")
            if port != self.cfg.daemon.port:
                _out(f"  configured port {self.cfg.daemon.port}, listening on {port}")
            _out(f"  uptime:  {d.get('uptime_s', '?')}s")
            _out(f"  project: {d.get('project_name', '?')}")
            _out(f"  repo:    {d.get('repo_path', '?')}")
            _out(f"  files:   {d.get('files', 0)}  symbols: {d.get('symbols', 0)}")
            _out(f"  graph:   {d.get('graph_nodes', 0)} nodes, {d.get('graph_edges', 0)} edges")
            if (d.get("reindex") or {}).get("running"):
                _out(f"  {_WARN}reindex: in progress{_PROMPT_RESET}")
            return
        if self._daemon_running():
            _out(f"{_WARN}● process running but HTTP not responding{_PROMPT_RESET}")
        else:
            _out(f"{_ERR}● not running{_PROMPT_RESET}  — try: start")

    def _run_cli_bg(self, *args: str) -> None:
        cmd = [sys.executable, "-m", "cortex.cli", *args]
        if self._config_opt:
            cmd.extend(["--config", self._config_opt])
        # Detach the spawned daemon from this shell so closing the
        # interactive shell doesn't kill the daemon.
        #   POSIX  → `start_new_session=True` (calls setsid())
        #   Windows → DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, both
        #             of which are required to fully orphan the child.
        kwargs: dict = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "cwd": str(self.cfg.project_root),
        }
        if sys.platform == "win32":
            DETACHED_PROCESS = 0x00000008
            CREATE_NEW_PROCESS_GROUP = 0x00000200
            kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)

    def _start(self) -> None:
        if self._daemon_running():
            _out(f"{_WARN}daemon already running{_PROMPT_RESET}")
            self._status()
            return
        self._run_cli_bg("start")
        _out(f"{_OK}starting cortexd in background…{_PROMPT_RESET}  (status)")

    def _stop(self) -> None:
        from click.testing import CliRunner

        from cortex.cli import main

        args = ["stop"]
        if self._config_opt:
            args.extend(["--config", self._config_opt])
        result = CliRunner().invoke(main, args)
        if result.output:
            sys.stdout.write(result.output)
            if not result.output.endswith("\n"):
                _out()

    def _restart(self) -> None:
        self._stop()
        import time

        time.sleep(1)
        self._start()

    def _reindex(self, arg: str) -> None:
        parts = shlex.split(arg) if arg else []
        workers, full, with_skills = 0, False, False
        i = 0
        while i < len(parts):
            p = parts[i]
            if p in ("--workers", "-w") and i + 1 < len(parts):
                workers = int(parts[i + 1])
                i += 2
                continue
            if p == "--full":
                full = True
            elif p in ("--with-skills", "--skills"):
                with_skills = True
            i += 1

        base = self._api_base()
        if base:
            import httpx

            try:
                r = httpx.post(
                    f"{base}/api/reindex",
                    json={"workers": workers, "full": full, "with_skills": with_skills},
                    timeout=10,
                )
                if r.status_code == 409:
                    _out(f"{_WARN}reindex already running{_PROMPT_RESET}")
                    return
                r.raise_for_status()
                _out(f"{_OK}reindex started{_PROMPT_RESET}")
            except Exception as e:
                _out(f"{_ERR}{e}{_PROMPT_RESET}", err=True)
            return

        _out(f"{_DIM}daemon not up — running CLI reindex…{_PROMPT_RESET}")
        from click.testing import CliRunner

        from cortex.cli import main

        args = ["reindex"]
        if full:
            args.append("--full")
        if workers:
            args.extend(["--workers", str(workers)])
        if with_skills:
            args.append("--with-skills")
        if self._config_opt:
            args.extend(["--config", self._config_opt])
        result = CliRunner().invoke(main, args)
        if result.output:
            sys.stdout.write(result.output)

    def _api_print(self, path: str, params: dict | None = None) -> None:
        import httpx

        base = self._api_base()
        if not base:
            _out(f"{_ERR}daemon not running{_PROMPT_RESET} — start", err=True)
            return
        try:
            r = httpx.get(f"{base}{path}", params=params or {}, timeout=30)
            r.raise_for_status()
            _out(json.dumps(r.json(), indent=2)[:12000])
        except Exception as e:
            _out(f"{_ERR}{e}{_PROMPT_RESET}", err=True)

    def _find(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} find <symbol>", err=True)
            return
        self._api_print("/api/symbols", {"name": arg.strip()})

    def _usages(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} usages <symbol>", err=True)
            return
        self._api_print("/api/usages", {"name": arg.strip()})

    def _metadata(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} metadata <path>", err=True)
            return
        path = self._resolve(arg.strip())
        try:
            q = str(path.relative_to(self.cfg.repo_path.resolve()))
        except ValueError:
            q = str(path)
        self._api_print("/api/metadata", {"path": q})

    def _issues(self, arg: str) -> None:
        params = {}
        if arg.strip():
            path = self._resolve(arg.strip())
            try:
                params["path"] = str(path.relative_to(self.cfg.repo_path.resolve()))
            except ValueError:
                params["path"] = str(path)
        self._api_print("/api/issues", params)

    def _deps(self, arg: str) -> None:
        if not arg.strip():
            _out(f"{_ERR}usage:{_PROMPT_RESET} deps <path>", err=True)
            return
        path = self._resolve(arg.strip())
        try:
            q = str(path.relative_to(self.cfg.repo_path.resolve()))
        except ValueError:
            q = str(path)
        self._api_print("/api/dependencies", {"path": q})

    def _context(self, arg: str) -> None:
        parts = shlex.split(arg) if arg else []
        budget = int(parts[0]) if parts and parts[0].isdigit() else 4000
        self._api_print("/api/project-context", {"budget": budget})

    def _dashboard(self) -> None:
        base = self._api_base()
        if not base:
            _out(f"{_ERR}daemon not running{_PROMPT_RESET}", err=True)
            return
        _out(f"Opening {base}")
        webbrowser.open(base)

    def _skills(self) -> None:
        base = self._api_base()
        if not base:
            _out(", ".join(self.cfg.skills) or "(none)")
            return
        import httpx

        try:
            skills = httpx.get(f"{base}/api/skills", timeout=3).json()
        except Exception as e:
            _out(f"{_ERR}{e}{_PROMPT_RESET}", err=True)
            return
        for s in skills:
            ok = "ok" if s.get("healthy") else "fail"
            _out(f"  {s.get('name', '?'):12} {s.get('version', '?'):8} {ok:4}  tools={s.get('tools', 0)}")

    def _init(self, arg: str) -> None:
        from click.testing import CliRunner

        from cortex.cli import main

        args = ["init"] + (shlex.split(arg) if arg else [])
        if self._config_opt:
            args.extend(["--config", self._config_opt])
        result = CliRunner().invoke(main, args)
        if result.output:
            sys.stdout.write(result.output)


def _setup_readline(history_path: Path) -> None:
    try:
        import readline
    except ImportError:
        return
    try:
        if history_path.is_file():
            readline.read_history_file(str(history_path))
        readline.set_history_length(500)
        import atexit

        history_path.parent.mkdir(parents=True, exist_ok=True)
        atexit.register(readline.write_history_file, str(history_path))
    except Exception:
        pass


def run_shell(config_path: str | None = None) -> None:
    try:
        from cortex.cli import _load_config

        cfg = _load_config(config_path)
    except Exception as e:
        _out(f"{_ERR}Not in a Cortex project.{_PROMPT_RESET}", err=True)
        _out(f"  {e}")
        _out("\nRun: cortex init")
        raise SystemExit(1) from e

    hist = cfg.project_root / ".cortex" / "shell_history"
    _setup_readline(hist)

    CortexShell(cfg, config_path).run()
