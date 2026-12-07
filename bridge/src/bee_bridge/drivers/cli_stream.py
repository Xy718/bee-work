from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path

from bee_bridge.config import BridgeConfig, build_enhanced_env, resolve_executable
from bee_bridge.drivers.base import CapabilityDescriptor, DriverProbeResult, TurnRequest, TurnStreamEvent


@dataclass
class CliDriverSpec:
    driver_id: str
    executable: str
    version_args: list[str] = field(default_factory=lambda: ["--version"])
    models: list[str] = field(default_factory=list)
    capabilities: CapabilityDescriptor = field(default_factory=CapabilityDescriptor)
    build_command: Callable[[str, TurnRequest], tuple[list[str], str | None]] | None = None
    parse_line: Callable[[str, dict], list[TurnStreamEvent]] | None = None


class CliStreamDriver:
    driver_kind = "cli_stream"

    def __init__(self, spec: CliDriverSpec, config: BridgeConfig) -> None:
        self.driver_id = spec.driver_id
        self._spec = spec
        self._config = config

    async def probe(self) -> DriverProbeResult:
        exe = resolve_executable(self._spec.executable, self._config.extra_paths)
        if not exe:
            return DriverProbeResult(
                driver_id=self.driver_id,
                driver_kind=self.driver_kind,
                available=False,
                status="not_installed",
                detail=f"Command '{self._spec.executable}' not found in PATH",
                models=list(self._spec.models),
                capabilities=self._spec.capabilities,
            )
        version = ""
        try:
            proc = await asyncio.create_subprocess_exec(
                exe,
                *self._spec.version_args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=build_enhanced_env(self._config.extra_paths),
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
            version = stdout.decode("utf-8", errors="replace").strip().splitlines()[0] if stdout else ""
        except Exception as exc:
            version = str(exc)

        return DriverProbeResult(
            driver_id=self.driver_id,
            driver_kind=self.driver_kind,
            available=True,
            status="ready",
            version=version,
            detail=exe,
            models=list(self._spec.models),
            capabilities=self._spec.capabilities,
        )

    async def run_turn(
        self,
        request: TurnRequest,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[TurnStreamEvent]:
        exe = resolve_executable(self._spec.executable, self._config.extra_paths)
        if not exe:
            yield TurnStreamEvent(type="error", content=f"Executable '{self._spec.executable}' not found")
            return

        if not self._spec.build_command or not self._spec.parse_line:
            yield TurnStreamEvent(type="error", content=f"Driver '{self.driver_id}' is missing command builder")
            return

        cmd, stdin_text = self._spec.build_command(exe, request)
        cwd = str(Path(request.working_dir).expanduser().resolve()) if request.working_dir else str(Path.home())
        env = build_enhanced_env(self._config.extra_paths, self._config.extra_env)

        yield TurnStreamEvent(type="state", data={"state": "thinking"})
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
            start_new_session=True,
        )

        if stdin_text is not None and proc.stdin is not None:
            proc.stdin.write(stdin_text.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()

        parse_state: dict = {"emitted_text": False}

        async def _kill_group() -> None:
            if proc.returncode is not None:
                return
            try:
                os.killpg(proc.pid, signal.SIGINT)
                await asyncio.sleep(0.3)
                if proc.returncode is None:
                    os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except Exception:
                proc.kill()

        try:
            assert proc.stdout is not None
            while True:
                if cancel_event.is_set():
                    await _kill_group()
                    yield TurnStreamEvent(type="error", content="Turn cancelled by user")
                    return

                read_task = asyncio.create_task(proc.stdout.readline())
                cancel_task = asyncio.create_task(cancel_event.wait())
                done, pending = await asyncio.wait(
                    {read_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for t in pending:
                    t.cancel()

                if cancel_task in done and cancel_event.is_set():
                    await _kill_group()
                    yield TurnStreamEvent(type="error", content="Turn cancelled by user")
                    return

                raw_line = read_task.result()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                for ev in self._spec.parse_line(line, parse_state):
                    yield ev

            rc = await proc.wait()
            stderr_bytes = await proc.stderr.read() if proc.stderr else b""
            stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()

            if rc != 0 and not parse_state.get("reported_error"):
                yield TurnStreamEvent(
                    type="error",
                    content=stderr_text or f"Process exited with code {rc}",
                    data={"returncode": rc},
                )
                return

            if not parse_state.get("reported_done"):
                yield TurnStreamEvent(type="done")
        except Exception as exc:
            await _kill_group()
            yield TurnStreamEvent(type="error", content=str(exc))
