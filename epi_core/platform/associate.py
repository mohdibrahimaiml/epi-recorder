"""
EPI File Association — Register .epi as an OS file type.

The embedded viewer lives inside the `.epi` archive, but operating systems do
not execute code from inside a file automatically. Double-click support
therefore requires a registered external handler application.

For Windows, the preferred path is the packaged installer which registers the
installed `epi.exe` system-wide via HKLM. The helper functions in this module
remain useful for pip installs, repair flows, and cross-platform fallback.

    Windows:  HKEY_CURRENT_USER\\Software\\Classes (via winreg)
    macOS:    ~/Library/Application Support/EPI/EPI Viewer.app (Info.plist)
    Linux:    ~/.local/share/mime + ~/.local/share/applications (xdg-mime)

Usage:
    from epi_core.platform.associate import register_file_association
    register_file_association()           # Register .epi file type
    unregister_file_association()         # Clean removal
"""

import os
import shutil
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path
from typing import Optional

from epi_core.paths import state_file


# ============================================================
# Windows
# ============================================================

_WINDOWS_INVALID_PATH_CHARS = set('<>"|?*')


def _has_windows_invalid_path_chars(path: Path) -> bool:
    """Return True when a path string cannot be a valid Windows filesystem path."""
    text = str(path)
    if any(char in text for char in _WINDOWS_INVALID_PATH_CHARS):
        return True

    first_colon = text.find(":")
    if first_colon == -1:
        return False

    has_drive_prefix = len(text) >= 2 and first_colon == 1 and text[0].isalpha()
    return not has_drive_prefix or ":" in text[2:]


def _resolve_windows_launcher_dir(preferred: Optional[Path] = None) -> Path:
    """Return a writable directory for Windows launcher/registration helper files."""
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)
    candidates.extend([
        Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "EPILabs",
        Path(tempfile.gettempdir()) / "EPILabs",
        Path.cwd() / ".epi_associate" / "EPILabs",
        Path.home() / ".epi" / "launcher",
    ])

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if _has_windows_invalid_path_chars(candidate):
            continue
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".epi_write_probe"
            probe.write_text("ok", encoding="ascii")
            probe.unlink(missing_ok=True)
            return candidate
        except Exception:
            continue

    raise PermissionError("Could not find a writable EPILabs launcher directory")


def _write_windows_script(path: Path, content: str) -> Path:
    """Write Windows script files without a UTF BOM so WSH can execute them.

    In locked-down environments AppData paths can be read-only. In that case,
    fall back to a writable temp location so registration can still proceed.
    """
    target_dir = _resolve_windows_launcher_dir(path.parent)
    target_path = target_dir / path.name
    target_path.write_text(content, encoding="ascii", newline="\r\n")
    return target_path


def _resolve_self_heal_command(python_exe: Optional[Path] = None) -> str:
    """Return the most stable command for login-time self-heal."""
    python_exe = python_exe or Path(sys.executable)

    adjacent_epi = python_exe.parent / "epi.exe"
    if adjacent_epi.exists():
        return f'"{adjacent_epi}" associate --force'

    epi_on_path = shutil.which("epi.exe")
    if epi_on_path:
        return f'"{epi_on_path}" associate --force'

    return f'"{python_exe}" -m epi_core.platform.associate'


def _get_windows_default_icon(python_exe: Optional[Path] = None) -> str:
    """Return the registry value for the Windows `.epi` file icon."""
    python_exe = python_exe or Path(sys.executable)

    icon_candidates = [python_exe.parent / "epi.ico"]
    try:
        packaged_icon = Path(resources.files("epi_core").joinpath("assets", "epi.ico"))
        icon_candidates.append(packaged_icon)
    except Exception:
        pass

    for candidate in icon_candidates:
        if candidate.exists() and candidate.stat().st_size > 0:
            return f'"{candidate.absolute()}"'

    adjacent_epi = python_exe.parent / "epi.exe"
    if adjacent_epi.exists() and adjacent_epi.stat().st_size > 0:
        return f'"{adjacent_epi.absolute()}",0'

    return f'"{python_exe.absolute()}",0'

def _get_epi_launcher_vbs(python_exe: Optional[Path] = None) -> Path:
    """Create and return the path to the VBScript launcher.

    Double-click should prefer the same `epi view "%1"` path the CLI uses.
    That keeps the rendered viewer aligned with the current artifact contents
    and verification context, instead of reopening stale embedded HTML.

    If no usable runtime command is available, the launcher falls back to
    extracting the embedded viewer.html directly from the .epi archive.
    """
    python_exe = python_exe or Path(sys.executable)
    launcher_dir = _resolve_windows_launcher_dir()
    vbs_path = launcher_dir / "launch.vbs"

    adjacent_epi = python_exe.parent / "epi.exe"
    if adjacent_epi.exists() and adjacent_epi.stat().st_size > 0:
        view_command = f'"{adjacent_epi.absolute()}" view "%1"'
    else:
        epi_on_path = shutil.which("epi.exe")
        if epi_on_path:
            view_command = f'"{Path(epi_on_path).absolute()}" view "%1"'
        else:
            pythonw = python_exe.parent / "pythonw.exe"
            if pythonw.exists() and pythonw.stat().st_size > 0:
                view_command = f'"{pythonw.absolute()}" -m epi_cli view "%1"'
            else:
                view_command = f'"{python_exe.absolute()}" -m epi_cli view "%1"'

    escaped_view_command = view_command.replace('"', '""')

    vbs_content = f"""On Error Resume Next
If WScript.Arguments.Count < 1 Then
    WScript.Quit 1
End If

Dim epiPath, zipPath, fso, tempFolder, shell, zipNs, destNs, viewerPath, sh, i, viewerCommand, exitCode
epiPath = WScript.Arguments(0)
Set fso = CreateObject("Scripting.FileSystemObject")
If Not fso.FileExists(epiPath) Then
    WScript.Quit 2
End If
epiPath = fso.GetAbsolutePathName(epiPath)

' -- Housekeeping: remove stale epi_view_* folders from previous runs --
' The viewer file must stay on disk while the browser reads it, so this only
' deletes folders older than a day -- never anything created in this run.
Dim parentFolder, subFolder
Set parentFolder = fso.GetFolder(fso.GetSpecialFolder(2))
If Err.Number = 0 Then
    For Each subFolder In parentFolder.SubFolders
        If Err.Number <> 0 Then Exit For
        If Left(subFolder.Name, 9) = "epi_view_" Then
            If DateDiff("h", subFolder.DateLastModified, Now) > 24 Then
                subFolder.Delete True
            End If
        End If
    Next
End If
Err.Clear

' -- Primary path: delegate to the installed CLI --
Set sh = CreateObject("WScript.Shell")
viewerCommand = "{escaped_view_command}"
viewerCommand = Replace(viewerCommand, "%1", Chr(34) & epiPath & Chr(34))
exitCode = sh.Run(viewerCommand, 0, True)
If Err.Number = 0 And exitCode = 0 Then
    WScript.Quit 0
End If
Err.Clear

' -- Fallback: extract viewer.html directly from the archive --
' The ZIP payload does not start at a fixed offset: bare legacy ZIPs start
' at 0, legacy EPI1 has a varying-length header, and envelope-v2 has a
' 128-byte header plus variable-length viewer HTML before the payload. So we
' locate the payload start instead of trusting an offset: bare PK at 0,
' first PK signature in a bounded window after EPI1 magic, or the sentinel
' marker after "<!--" envelope magic. Unknown layouts quit (10) rather than
' feeding header bytes to Shell.Application as a fake ZIP.

tempFolder = fso.BuildPath(fso.GetSpecialFolder(2), "epi_view_" & Replace(fso.GetTempName, ".tmp", ""))
If Not fso.FolderExists(tempFolder) Then
    fso.CreateFolder tempFolder
End If
If Err.Number <> 0 Then WScript.Quit 6
Err.Clear

zipPath = fso.BuildPath(tempFolder, "archive.zip")

Dim adoIn, adoOut, fileBytes, fileLen, zipStart, probeEnd, markerPos, needle, nc
Dim m0, m1, m2, m3
Set adoIn = CreateObject("ADODB.Stream")
If Err.Number <> 0 Then WScript.Quit 7
adoIn.Type = 1
adoIn.Open
adoIn.LoadFromFile epiPath
If Err.Number <> 0 Then WScript.Quit 8
adoIn.Position = 0
fileBytes = adoIn.Read()
fileLen = LenB(fileBytes)
zipStart = -1
If fileLen >= 4 Then
    m0 = AscB(MidB(fileBytes, 1, 1))
    m1 = AscB(MidB(fileBytes, 2, 1))
    m2 = AscB(MidB(fileBytes, 3, 1))
    m3 = AscB(MidB(fileBytes, 4, 1))
    If m0 = 80 And m1 = 75 And m2 = 3 And m3 = 4 Then
        ' Bare ZIP (legacy-zip): payload starts at byte 0
        zipStart = 0
    ElseIf m0 = 69 And m1 = 80 And m2 = 73 And m3 = 49 Then
        ' Legacy EPI1 ("EPI1"): probe bounded window for the ZIP start
        probeEnd = 68
        If fileLen < probeEnd Then probeEnd = fileLen
        For i = 5 To probeEnd - 3
            If AscB(MidB(fileBytes, i, 1)) = 80 And AscB(MidB(fileBytes, i + 1, 1)) = 75 And AscB(MidB(fileBytes, i + 2, 1)) = 3 And AscB(MidB(fileBytes, i + 3, 1)) = 4 Then
                zipStart = i - 1
                Exit For
            End If
        Next
    ElseIf m0 = 60 And m1 = 33 And m2 = 45 And m3 = 45 Then
        ' Envelope-v2 ("<!--"): payload follows the EPI_ZIP_PAYLOAD_START marker.
        ' NOTE: the needle must be a byte string (ChrB). A plain Unicode
        ' string needle makes InStrB silently return 0 against a byte array.
        Err.Clear
        needle = ""
        For Each nc In Array(69,80,73,95,90,73,80,95,80,65,89,76,79,65,68,95,83,84,65,82,84)
            needle = needle & ChrB(nc)
        Next
        markerPos = InStrB(1, fileBytes, needle)
        If Err.Number = 0 And markerPos > 0 Then
            ' 21 (needle) + 1 (space) + 3 ("-->") + 1 (newline) past needle start
            zipStart = markerPos - 1 + 26
        End If
    End If
End If
If zipStart < 0 Then WScript.Quit 10
adoIn.Position = zipStart

Set adoOut = CreateObject("ADODB.Stream")
adoOut.Type = 1
adoOut.Open
adoOut.Write adoIn.Read()
adoOut.SaveToFile zipPath, 2
adoOut.Close
adoIn.Close
If Err.Number <> 0 Then WScript.Quit 9
Err.Clear

Set shell = CreateObject("Shell.Application")
Set zipNs = shell.NameSpace(zipPath)
If zipNs Is Nothing Then
    WScript.Quit 3
End If
Set destNs = shell.NameSpace(tempFolder)
If destNs Is Nothing Then
    WScript.Quit 5
End If
destNs.CopyHere zipNs.Items(), 16

viewerPath = fso.BuildPath(tempFolder, "viewer.html")
For i = 1 To 200
    If fso.FileExists(viewerPath) Then Exit For
    WScript.Sleep 100
Next
If Not fso.FileExists(viewerPath) Then
    WScript.Quit 4
End If

sh.Run Chr(34) & viewerPath & Chr(34), 1, False
"""
    return _write_windows_script(vbs_path, vbs_content)


def _get_self_heal_vbs(python_exe: Optional[Path] = None) -> Path:
    """Create and return the path to the self-healing VBScript.

    This VBS is added to HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
    so it fires on every Windows login. It re-registers the .epi file association
    if the registry keys are ever deleted (e.g. by Windows Update, system restore,
    antivirus, or registry cleaners).

    Embeds the full path to the Python executable used at registration time, so
    on login the same Python runs re-registration (no reliance on PATH). This
    ensures the fix persists after restart.
    WindowStyle=0 hides the console — completely silent on every login.
    """
    python_exe = python_exe or Path(sys.executable)
    heal_command = _resolve_self_heal_command(python_exe).replace('"', '""')

    launcher_dir = _resolve_windows_launcher_dir()
    vbs_path = launcher_dir / "self_heal.vbs"

    vbs_content = (
        '\'  EPI self-heal: re-registers .epi file association on every login.\r\n'
        '\'  Silent (WindowStyle=0). Safe to run repeatedly (idempotent).\r\n'
        'Dim oShell, healCommand\r\n'
        'Set oShell = CreateObject("WScript.Shell")\r\n'
        f'healCommand = "{heal_command}"\r\n'
        '\r\n'
        '\' Use cmd /c to ensure python -m works even without a direct file association for .py\r\n'
        'oShell.Run "cmd /c " & healCommand, 0, False\r\n'
    )
    return _write_windows_script(vbs_path, vbs_content)


def _get_epi_command() -> str:
    """Return the shell open command for .epi files.

    Prefer direct executable/module launches so double-click does not depend on
    Windows Script Host. That keeps the common open path working even on
    locked-down enterprise machines where `.vbs` execution is blocked.
    """
    python_exe = Path(sys.executable)

    adjacent_epi = python_exe.parent / "epi.exe"
    if adjacent_epi.exists() and adjacent_epi.stat().st_size > 0:
        return f'"{adjacent_epi.absolute()}" view "%1"'

    epi_on_path = shutil.which("epi.exe")
    if epi_on_path:
        epi_path = Path(epi_on_path)
        try:
            if epi_path.exists() and epi_path.stat().st_size > 0:
                return f'"{epi_path.absolute()}" view "%1"'
        except Exception:
            pass

    pythonw = python_exe.parent / "pythonw.exe"
    if pythonw.exists() and pythonw.stat().st_size > 0:
        return f'"{pythonw.absolute()}" -m epi_cli view "%1"'

    if python_exe.exists() and python_exe.stat().st_size > 0:
        return f'"{python_exe.absolute()}" -m epi_cli view "%1"'

    return f'"{python_exe.absolute()}" -m epi_cli view "%1"'


def _get_user_open_command() -> str:
    """Return a stable HKCU open command for PyPI/GitHub installs."""
    return _get_epi_command()


def _get_expected_open_command(scope: Optional[str]) -> str:
    """Expected open command by effective association scope."""
    if scope == "HKLM":
        return _get_epi_command()
    return _get_user_open_command()


def _get_compatible_open_commands(scope: Optional[str]) -> set[str]:
    """Return accepted Windows open commands for the current install.

    Older EPI installs registered `view --browser "%1"` as the default open
    command. That path still works, so diagnostics should treat it as healthy
    instead of forcing unnecessary association repairs.
    """
    expected = _get_expected_open_command(scope)
    compatible = {expected}

    if ' view "%1"' in expected:
        compatible.add(expected.replace(' view "%1"', ' view --browser "%1"'))
    elif ' view --browser "%1"' in expected:
        compatible.add(expected.replace(' view --browser "%1"', ' view "%1"'))

    return compatible


def _shellexecute_wait(exe: str, params: str, timeout_ms: int = 8000) -> None:
    """Launch exe+params via ShellExecuteExW and wait for the process to finish.

    ShellExecuteExW creates the child process WITHOUT inheriting the calling
    process's MSIX package context.  This is the only way to write to the
    REAL HKCU registry from within a Store Python (MSIX Desktop Bridge) process:

        winreg / ctypes RegCreateKeyEx  → virtualized (per-package store)
        subprocess(['reg', 'add', ...]) → child inherits MSIX context → also virtualized
        ShellExecuteExW                 → new process, NO package context → real HKCU ✓

    Raises RuntimeError if ShellExecuteExW fails to launch.
    """
    import ctypes
    from ctypes import wintypes

    SEE_MASK_NOCLOSEPROCESS = 0x00000040

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize",         wintypes.DWORD),
            ("fMask",          wintypes.ULONG),
            ("hwnd",           wintypes.HWND),
            ("lpVerb",         wintypes.LPCWSTR),
            ("lpFile",         wintypes.LPCWSTR),
            ("lpParameters",   wintypes.LPCWSTR),
            ("lpDirectory",    wintypes.LPCWSTR),
            ("nShow",          ctypes.c_int),
            ("hInstApp",       wintypes.HINSTANCE),
            ("lpIDList",       ctypes.c_void_p),
            ("lpClass",        wintypes.LPCWSTR),
            ("hkeyClass",      wintypes.HKEY),
            ("dwHotKey",       wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess",       wintypes.HANDLE),
        ]

    sei = SHELLEXECUTEINFOW()
    sei.cbSize     = ctypes.sizeof(SHELLEXECUTEINFOW)
    sei.fMask      = SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb     = "open"
    sei.lpFile     = exe
    sei.lpParameters = params
    sei.nShow      = 0   # SW_HIDE

    shell32 = ctypes.windll.shell32
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise RuntimeError(
            f"ShellExecuteExW({exe!r}) failed — error {ctypes.GetLastError()}"
        )

    if sei.hProcess:
        ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, timeout_ms)
        ctypes.windll.kernel32.CloseHandle(sei.hProcess)


def _run_windows_reg_command(args: list[str], timeout_ms: int = 8000) -> str:
    """Run reg.exe outside packaged/virtualized Python contexts and capture stdout."""
    # Create the temp file in the system temp directory (not launcher_dir/LOCALAPPDATA)
    # so that the host cmd.exe (outside the MSIX container) and the python process
    # (inside the container) can both access the same physical file.
    fd, output_name = tempfile.mkstemp(prefix="reg_", suffix=".txt")
    os.close(fd)
    output_path = Path(output_name)

    try:
        quoted_args = subprocess.list2cmdline(args)
        cmd_params = f'/c reg {quoted_args} > "{output_path}" 2>&1'
        _shellexecute_wait("cmd.exe", cmd_params, timeout_ms=timeout_ms)
        return output_path.read_text(encoding="utf-8", errors="ignore")
    finally:
        # Retry once with a short delay: cmd.exe output redirection may hold
        # the file handle briefly after the process exits (conhost.exe flush).
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            try:
                import time as _time
                _time.sleep(0.2)
                output_path.unlink(missing_ok=True)
            except OSError:
                pass  # Leave it — harmless stale file


def _register_windows_via_reg_add(open_cmd: str, icon_cmd: str, self_heal_cmd: Optional[str] = None) -> None:
    """Write the per-user Windows association using hidden `reg add` calls.

    If self_heal_cmd is provided, it is added to the HKCU Run key to ensure
    persistence across Windows updates and registry cleaning.
    """
    commands = [
        ["add", r"HKCU\Software\Classes\.epi", "/ve", "/d", "EPIRecorder.File", "/f"],
        ["add", r"HKCU\Software\Classes\EPIRecorder.File", "/ve", "/d", "EPI Recording File", "/f"],
        ["add", r"HKCU\Software\Classes\EPIRecorder.File\shell\open\command", "/ve", "/d", open_cmd, "/f"],
        ["add", r"HKCU\Software\Classes\EPIRecorder.File\DefaultIcon", "/ve", "/d", icon_cmd, "/f"],
        ["delete", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.epi\UserChoice", "/f"],
    ]

    if self_heal_cmd:
        commands.append(["add", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run", "/v", "EPIRecorder", "/d", self_heal_cmd, "/f"])

    failures = []
    for args in commands:
        output = _run_windows_reg_command(args, timeout_ms=10000)
        if "The operation completed successfully." not in output:
            if args[0] == "delete" and "unable to find the specified registry key or value" in output.lower():
                continue
            failures.append("reg " + " ".join(args) + f" -> {output.strip()}")

    if failures:
        raise RuntimeError("Windows registry fallback failed:\n" + "\n".join(failures))


def _try_update_hklm_open_command(open_cmd: str) -> bool:
    """Opportunistically update the HKLM open command when we have write access.

    HKLM is the permanent fallback when HKCU gets wiped (profile resets, sync).
    Docker Desktop and VS Code write here during install (admin-time). For
    pip installs, we can often still update it if the user is in the
    Administrators group — silently no-op if we don't have permission.

    Returns True if HKLM was updated successfully.
    """
    try:
        import winreg
        key_path = r"Software\Classes\EPIRecorder.File\shell\open\command"
        k = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_SET_VALUE
        )
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, open_cmd)
        k.Close()
        return True
    except Exception:
        return False  # No admin rights — silently skip


def _register_task_scheduler_self_heal(epi_exe_path: str) -> None:
    """Register a Task Scheduler logon task for persistent self-healing.

    Inspired by Docker Desktop and VS Code: Task Scheduler tasks are stored
    in C:\\Windows\\System32\\Tasks\\ (a system directory), NOT in HKCU.
    This means they survive HKCU profile resets that wipe the Run key and
    the file-association keys simultaneously — the failure mode that causes
    double-click to stop working after Windows updates or profile sync.

    On every login the task silently re-runs 'epi associate --force',
    restoring the HKCU keys if they were wiped. /f replaces any existing
    task with the same name (idempotent).
    """
    # Construct the schtasks command via ShellExecuteExW so it works from
    # packaged (MSIX) Python just like the reg.exe calls above.
    task_name = r"EpiLabs\EpiRecorderAssociate"
    # /sc onlogon + /delay 0000:30 = run 30 s after logon (avoids startup rush)
    # /rl limited = run with normal user rights (no UAC prompt)
    # /f = force-replace any existing task with the same name
    schtasks_args = (
        f'schtasks /create /f /rl limited /sc onlogon /delay 0000:30 '
        f'/tn "{task_name}" '
        f'/tr "\\"{epi_exe_path}\\" associate --force"'
    )
    try:
        _shellexecute_wait("cmd.exe", f"/c {schtasks_args}", timeout_ms=10000)
    except Exception:
        pass  # Non-fatal: Run-key fallback already set


def register_windows() -> None:
    """Register .epi file association on Windows via HKCU registry.

    Uses hidden `reg add` / `reg delete` commands routed through
    ShellExecuteExW so writes land in the real HKCU hive even under packaged
    Python contexts.

    Self-heal strategy (Docker Desktop / VS Code inspired):
    1. HKCU Run key  — fires on login via WScript; fast but wiped with HKCU
    2. Task Scheduler — stored in C:\\Windows\\System32\\Tasks\\, survives
       HKCU profile resets; re-registers the association on every login
    """
    import ctypes

    python_exe = Path(sys.executable)
    open_cmd = _get_user_open_command()
    icon_cmd = _get_windows_default_icon(python_exe)

    # Prepare self-heal launcher (Run key — first line of defence)
    try:
        vbs_path = _get_self_heal_vbs(python_exe)
        self_heal_cmd = f'wscript.exe //nologo "{vbs_path.absolute()}"'
    except Exception:
        self_heal_cmd = None

    _register_windows_via_reg_add(open_cmd, icon_cmd, self_heal_cmd=self_heal_cmd)
    query_output = _run_windows_reg_command(
        ["query", r"HKCU\Software\Classes\.epi", "/ve"],
        timeout_ms=5000,
    )
    if "EPIRecorder.File" not in query_output:
        raise RuntimeError("Windows registry association could not be verified after registration.")

    # Keep HKLM open command in sync when possible (no-op if not admin).
    # HKLM is the permanent fallback when HKCU gets wiped — having a valid
    # HKLM command ensures double-click always works even without HKCU.
    _try_update_hklm_open_command(open_cmd)

    # Task Scheduler self-heal (Docker Desktop / VS Code approach):
    # Unlike the HKCU Run key, Task Scheduler tasks survive HKCU profile
    # resets, so the association is restored on next login even if Windows
    # wipes HKCU entirely. Non-fatal if it fails (Run key already set above).
    adjacent_epi = python_exe.parent / "epi.exe"
    epi_on_path = shutil.which("epi.exe")
    epi_for_task = str(adjacent_epi.absolute()) if adjacent_epi.exists() else (epi_on_path or "")
    if epi_for_task:
        _register_task_scheduler_self_heal(epi_for_task)

    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def register_windows_system() -> None:
    """Register .epi file association system-wide via HKLM (requires admin).

    HKLM associations:
    - Apply to ALL users on the machine (not just current user)
    - Cannot be overridden by Windows 10/11 UserChoice
    - Persist across Windows updates and Python reinstalls
    - Behave exactly like Docker and VS Code file associations

    This is called either:
    - By the Inno Setup installer (which requests admin at install time)
    - By `epi associate --system` which re-launches itself elevated via UAC

    Raises:
        PermissionError: if not running as administrator.
        RuntimeError: if registry writes fail.
    """
    import winreg
    import ctypes

    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise PermissionError(
            "HKLM registration requires administrator privileges. "
            "Run: epi associate --system  (triggers UAC prompt)"
        )

    open_cmd = _get_epi_command()
    icon_cmd = _get_windows_default_icon()
    errors = []

    keys = [
        (r"Software\Classes\.epi",                                        "",                   winreg.REG_SZ,  "EPIRecorder.File"),
        (r"Software\Classes\.epi\OpenWithProgids",                        "EPIRecorder.File",   winreg.REG_NONE, b""),
        (r"Software\Classes\EPIRecorder.File",                            "",                   winreg.REG_SZ,  "EPI Recording File"),
        (r"Software\Classes\EPIRecorder.File\shell\open\command",         "",                   winreg.REG_SZ,  open_cmd),
        (r"Software\Classes\EPIRecorder.File\DefaultIcon",                "",                   winreg.REG_SZ,  icon_cmd),
    ]

    for path, name, reg_type, value in keys:
        try:
            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, name, 0, reg_type, value)
        except Exception as e:
            errors.append(f"HKLM\\{path}: {e}")

    # Register as a capable application (Windows "Default Programs" integration)
    cap_base = r"Software\EPI Labs\EPI Recorder\Capabilities"
    try:
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, cap_base, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "ApplicationName", 0, winreg.REG_SZ, "EPI Recorder")
            winreg.SetValueEx(key, "ApplicationDescription", 0, winreg.REG_SZ,
                              "Verifiable execution evidence for AI systems")
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, cap_base + r"\FileAssociations", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, ".epi", 0, winreg.REG_SZ, "EPIRecorder.File")
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"Software\RegisteredApplications", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "EPI Recorder", 0, winreg.REG_SZ, cap_base)
    except Exception as e:
        errors.append(f"RegisteredApplications: {e}")

    if errors:
        raise RuntimeError("HKLM registry writes failed:\n" + "\n".join(f"  • {e}" for e in errors))

    # Notify shell
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def _elevate_and_register_system() -> None:
    """Re-launch the current process with admin privileges to write HKLM.

    Uses ShellExecuteW with verb='runas' which triggers the Windows UAC prompt.
    The re-launched process runs `epi associate --system --elevated` which
    calls register_windows_system() with admin rights and exits.

    This is the pip-install equivalent of a proper Windows installer.
    """
    import ctypes

    # Find epi.exe to elevate — prefer the current installation first so we do
    # not accidentally relaunch a stale PATH entry from another Python.
    epi_exe_path: str | None = None
    candidate = Path(sys.executable).parent / "epi.exe"
    if candidate.exists() and candidate.stat().st_size > 0:
        epi_exe_path = str(candidate)
    if not epi_exe_path:
        found = shutil.which("epi.exe")
        if found and Path(found).stat().st_size > 0:
            epi_exe_path = found
    if not epi_exe_path:
        raise RuntimeError(
            "Cannot find epi.exe for elevation. "
            "Run from an Administrator terminal: epi associate --system"
        )
    epi_exe = epi_exe_path

    # ShellExecuteW with "runas" triggers UAC elevation
    ret = ctypes.windll.shell32.ShellExecuteW(
        None,           # hwnd
        "runas",        # verb — triggers UAC "Do you want to allow..."
        epi_exe,        # file to run (the real epi.exe)
        "associate --system --elevated",  # args — internal flag, skip re-elevation
        None,           # working directory
        1,              # SW_SHOWNORMAL
    )

    if ret <= 32:
        # ShellExecuteW returns > 32 on success, ≤ 32 on error
        raise RuntimeError(
            f"UAC elevation failed (ShellExecuteW returned {ret}). "
            "Try running: epi associate --system  from an Administrator terminal."
        )


def unregister_windows() -> None:
    """Remove .epi file association from Windows registry."""
    import ctypes

    # Use reg.exe for deletes — same reason as register_windows():
    # winreg deletes from Store Python only affect the MSIX virtual store.
    def _reg_delete_tree(key_path: str) -> None:
        subprocess.run(
            ["reg", "delete", f"HKCU\\{key_path}", "/f"],
            capture_output=True,
        )   # Ignore returncode — missing key is fine

    _reg_delete_tree(r"Software\Classes\.epi")
    _reg_delete_tree(r"Software\Classes\EPIRecorder.File")

    # Remove self-heal Run key
    subprocess.run(
        ["reg", "delete",
         r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
         "/v", "EPIRecorder", "/f"],
        capture_output=True,
    )

    # Notify shell
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def _get_unix_epi_executable() -> Path | None:
    """Find the absolute path to the epi executable on macOS/Linux.

    Resolves at registration time so double-click works even when the
    desktop/shell does not have the same PATH as the installing terminal.
    """
    epi_path = shutil.which("epi")
    if epi_path:
        resolved = Path(epi_path).resolve()
        if resolved.exists() and resolved.stat().st_size > 0:
            return resolved

    adjacent = Path(sys.executable).parent / "epi"
    if adjacent.exists() and adjacent.stat().st_size > 0:
        return adjacent.resolve()

    return None


# ============================================================
# macOS
# ============================================================

def register_macos() -> None:
    """Register .epi file association on macOS via app bundle + lsregister."""
    import plistlib

    # Create a minimal .app bundle
    app_base = (
        Path.home()
        / "Library"
        / "Application Support"
        / "EPI"
        / "EPI Viewer.app"
    )
    contents = app_base / "Contents"
    macos_dir = contents / "MacOS"
    macos_dir.mkdir(parents=True, exist_ok=True)

    # Write Info.plist declaring UTI for .epi
    plist_data = {
        "CFBundleIdentifier": "com.epilabs.viewer",
        "CFBundleName": "EPI Viewer",
        "CFBundleVersion": "1.0",
        "CFBundleExecutable": "epi-open",
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeExtensions": ["epi"],
                "CFBundleTypeName": "EPI Recording File",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Owner",
            }
        ],
        "UTExportedTypeDeclarations": [
            {
                "UTTypeIdentifier": "com.epilabs.epi",
                "UTTypeConformsTo": ["public.zip-archive"],
                "UTTypeTagSpecification": {
                    "public.filename-extension": ["epi"]
                },
            }
        ],
    }
    plist_path = contents / "Info.plist"
    with open(plist_path, "wb") as f:
        plistlib.dump(plist_data, f)

    # Create launcher shell script with absolute epi path
    exe_path = macos_dir / "epi-open"
    epi_exe = _get_unix_epi_executable()
    if epi_exe:
        exe_path.write_text(f'#!/bin/bash\n"{epi_exe}" view "$1"\n', encoding="utf-8")
    else:
        python_exe = Path(sys.executable).resolve()
        exe_path.write_text(f'#!/bin/bash\n"{python_exe}" -m epi_cli view "$1"\n', encoding="utf-8")
    exe_path.chmod(0o755)

    # Register with Launch Services
    lsregister = (
        "/System/Library/Frameworks/CoreServices.framework"
        "/Versions/A/Frameworks/LaunchServices.framework"
        "/Versions/A/Support/lsregister"
    )
    if Path(lsregister).exists():
        subprocess.run(
            [lsregister, "-f", str(app_base)],
            capture_output=True, timeout=10
        )
        # Force LaunchServices database rebuild to avoid propagation delay
        subprocess.run(
            [lsregister, "-kill", "-r", "-domain", "local", "-domain", "user"],
            capture_output=True, timeout=15
        )
    else:
        _register_macos_osascript_fallback()

def _register_macos_osascript_fallback():
    """Fallback for macOS without lsregister (very old systems)."""
    # Just warn — osascript registration is unreliable
    print("[WARNING] macOS: lsregister not found. Run 'epi associate' after restarting Finder.")


def unregister_macos() -> None:
    """Remove .epi file association from macOS."""
    app_base = (
        Path.home()
        / "Library"
        / "Application Support"
        / "EPI"
        / "EPI Viewer.app"
    )
    if app_base.exists():
        shutil.rmtree(app_base, ignore_errors=True)

    # Unregister from Launch Services
    lsregister = (
        "/System/Library/Frameworks/CoreServices.framework"
        "/Versions/A/Frameworks/LaunchServices.framework"
        "/Versions/A/Support/lsregister"
    )
    if Path(lsregister).exists():
        subprocess.run(
            [lsregister, "-u", str(app_base)],
            capture_output=True,
        )


# ============================================================
# Linux
# ============================================================

def register_linux() -> None:
    """Register .epi file association on Linux via xdg-mime."""
    # 1. Write MIME type definition
    mime_dir = Path.home() / ".local" / "share" / "mime" / "packages"
    mime_dir.mkdir(parents=True, exist_ok=True)
    (mime_dir / "epi-recorder.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">\n'
        '  <mime-type type="application/x-epi-recording">\n'
        '    <comment>EPI Recording File</comment>\n'
        '    <glob pattern="*.epi"/>\n'
        '    <magic priority="50">\n'
        '      <match type="string" offset="0" value="PK"/>\n'
        '    </magic>\n'
        '  </mime-type>\n'
        '</mime-info>\n',
        encoding="utf-8",
    )

    # 2. Write .desktop launcher with absolute epi path
    desktop_dir = Path.home() / ".local" / "share" / "applications"
    desktop_dir.mkdir(parents=True, exist_ok=True)

    epi_exe = _get_unix_epi_executable()
    if epi_exe:
        exec_line = f'Exec="{epi_exe}" view %f\n'
    else:
        python_exe = Path(sys.executable).resolve()
        exec_line = f'Exec="{python_exe}" -m epi_cli view %f\n'

    (desktop_dir / "epi-viewer.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=EPI Viewer\n"
        f"{exec_line}"
        "MimeType=application/x-epi-recording;\n"
        "NoDisplay=true\n",
        encoding="utf-8",
    )

    # 3. Update MIME database and register default handler
    errors = []

    if shutil.which("update-mime-database"):
        mime_base = Path.home() / ".local" / "share" / "mime"
        try:
            r = subprocess.run(
                ["update-mime-database", str(mime_base)],
                capture_output=True, timeout=10
            )
            if r.returncode != 0:
                errors.append("update-mime-database failed")
        except Exception as e:
            errors.append(f"update-mime-database timeout/error: {e}")
    else:
        errors.append("update-mime-database not found (install: shared-mime-info)")

    if shutil.which("xdg-mime"):
        try:
            r = subprocess.run(
                ["xdg-mime", "default", "epi-viewer.desktop", "application/x-epi-recording"],
                capture_output=True, timeout=10
            )
            if r.returncode != 0:
                errors.append("xdg-mime default failed")
        except Exception as e:
            errors.append(f"xdg-mime timeout/error: {e}")
    else:
        errors.append("xdg-mime not found (install: xdg-utils)")


    if errors:
        print("[WARNING] Linux file association partially failed:")
        for e in errors:
            print(f"   - {e}")
        print("   Fix with: sudo apt install xdg-utils shared-mime-info")
        print("   Then run: epi associate")


def unregister_linux() -> None:
    """Remove .epi file association from Linux."""
    mime_xml = Path.home() / ".local" / "share" / "mime" / "packages" / "epi-recorder.xml"
    desktop_file = Path.home() / ".local" / "share" / "applications" / "epi-viewer.desktop"

    if mime_xml.exists():
        mime_xml.unlink()
    if desktop_file.exists():
        desktop_file.unlink()

    # Rebuild MIME database
    mime_base = Path.home() / ".local" / "share" / "mime"
    if mime_base.exists():
        subprocess.run(
            ["update-mime-database", str(mime_base)],
            capture_output=True,
        )


# ============================================================
# Unified Entry Points
# ============================================================

import json

# Registration flag under the EPI state dir ($EPI_HOME, else ~/.epi) via
# epi_core.paths. `_FLAG_PATH` stays as the patch point existing tests use;
# unpatched, `_flag_path()` resolves live so an EPI_HOME set after import
# (embeddings, tests) is honoured instead of the import-time home.
_FLAG_PATH = state_file(".filetype_registered")
_FLAG_PATH_AT_IMPORT = _FLAG_PATH


def _flag_path() -> Path:
    current = globals().get("_FLAG_PATH")
    if current is not None and str(current) != str(_FLAG_PATH_AT_IMPORT):
        return Path(current)
    return state_file(".filetype_registered")

# Bump when the Windows launcher format changes (e.g. Python-based -> standalone VBS).
# Ensures all users re-register and get the new launcher without needing --force.
_LAUNCHER_VERSION_WIN = 3

def _get_registration_state() -> dict:
    try:
        return json.loads(_flag_path().read_text(encoding="utf-8"))
    except Exception:
        return {}

def _set_registration_state():
    """Persist the current registration state so future calls can skip re-registration.

    Stores version, executable, platform, launcher_version, and the exact open
    command so that any change (upgrade, venv switch, launcher format) is detected.
    """
    try:
        _flag_path().parent.mkdir(parents=True, exist_ok=True)
        state = {
            "version": _get_epi_version(),
            "executable": sys.executable,
            "platform": sys.platform,
            "open_command": _get_user_open_command() if sys.platform == "win32" else None,
            "launcher_version": _LAUNCHER_VERSION_WIN if sys.platform == "win32" else None,
        }
        _flag_path().write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass  # Harmless — just means we re-register next run

def _needs_registration() -> bool:
    """
    Return True if (re)registration is needed.

    Four-layer check:
      1. Launcher format upgraded (e.g. v2 = standalone VBS) — re-register so all users get it
      2. Flag file: version or Python exe changed (upgrade, venv switch)
      3. Stored command changed (reinstall, editable install)
      4. OS state: registry/desktop file missing or pointing to a dead path
    """
    try:
        state = _get_registration_state()

        # Layer 0: Windows launcher format upgrade — ensure everyone gets standalone VBS
        if sys.platform == "win32":
            stored_launcher_version = state.get("launcher_version")
            if (
                stored_launcher_version is not None
                and stored_launcher_version < _LAUNCHER_VERSION_WIN
            ):
                return True

        # Layer 1: version or Python interpreter changed
        if (state.get("version") != _get_epi_version() or
                state.get("executable") != sys.executable):
            return True

        # Layer 2: the registered open command has changed
        if sys.platform == "win32":
            stored_cmd = state.get("open_command")
            if stored_cmd != _get_user_open_command():
                return True

        # Layer 3: live OS health check (self-healing)
        return _is_association_broken()
    except Exception:
        return True


def _query_reg_value(root: str, subkey: str, value_name: Optional[str] = None) -> Optional[str]:
    """Read a registry value via reg.exe and return its string payload."""
    try:
        args = ["reg", "query", rf"{root}\{subkey}"]
        if value_name is None:
            args.append("/ve")
        else:
            args.extend(["/v", value_name])
        output = subprocess.run(args, capture_output=True, text=True).stdout
    except Exception:
        return None

    import re as _re
    if "ERROR:" in output:
        return None

    match = _re.search(r"REG_\w+\s+(.+)", output)
    return match.group(1).strip() if match else None


def _get_windows_association_snapshot() -> dict:
    """Return the current Windows association state across HKCU and HKLM."""
    user_choice = _query_reg_value(
        "HKCU",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.epi\UserChoice",
        "ProgId",
    )

    hkcu_progid = _query_reg_value("HKCU", r"Software\Classes\.epi")
    hklm_progid = _query_reg_value("HKLM", r"Software\Classes\.epi")
    hkcu_cmd = _query_reg_value("HKCU", r"Software\Classes\EPIRecorder.File\shell\open\command")
    hklm_cmd = _query_reg_value("HKLM", r"Software\Classes\EPIRecorder.File\shell\open\command")

    effective_scope = None
    effective_progid = None
    registered_command = None

    if hkcu_progid == "EPIRecorder.File":
        effective_scope = "HKCU"
        effective_progid = hkcu_progid
        registered_command = hkcu_cmd
    elif hklm_progid == "EPIRecorder.File":
        effective_scope = "HKLM"
        effective_progid = hklm_progid
        registered_command = hklm_cmd

    return {
        "user_choice": user_choice,
        "hkcu_progid": hkcu_progid,
        "hklm_progid": hklm_progid,
        "hkcu_command": hkcu_cmd,
        "hklm_command": hklm_cmd,
        "effective_scope": effective_scope,
        "effective_progid": effective_progid,
        "registered_command": registered_command,
    }

def _is_association_broken() -> bool:
    """Perform a live health check on the OS file association."""
    try:
        if sys.platform == "win32":
            snapshot = _get_windows_association_snapshot()
            registered_command = snapshot.get("registered_command")

            if snapshot.get("effective_progid") != "EPIRecorder.File":
                return True

            if not registered_command:
                return True

            compatible_commands = _get_compatible_open_commands(snapshot.get("effective_scope"))
            if registered_command not in compatible_commands:
                return True

            import re as _re
            match = _re.search(r'"([^"]+)"', registered_command)
            if match and not Path(match.group(1)).exists():
                return True

        elif sys.platform == "darwin":
            app_base = Path.home() / "Library/Application Support/EPI/EPI Viewer.app"
            if not app_base.exists():
                return True

        elif sys.platform.startswith("linux"):
            desktop_file = Path.home() / ".local/share/applications/epi-viewer.desktop"
            if not desktop_file.exists():
                return True

        return False
    except Exception:
        return True

def get_association_diagnostics() -> dict:
    """
    Perform a deep diagnostic check of the file association.
    Focuses on Windows 11 'UserChoice' overrides and path validity.
    """
    diag = {"platform": sys.platform, "status": "OK", "issues": []}
    
    if sys.platform == "win32":
        import re as _re
        try:
            snapshot = _get_windows_association_snapshot()
            diag["user_choice"] = snapshot.get("user_choice")
            diag["association_scope"] = snapshot.get("effective_scope")
            diag["registered_command"] = snapshot.get("registered_command")
            diag["extension_progid"] = snapshot.get("effective_progid")
            diag["hkcu_extension_progid"] = snapshot.get("hkcu_progid")
            diag["hklm_extension_progid"] = snapshot.get("hklm_progid")

            prog_id = snapshot.get("user_choice")
            if prog_id and prog_id != "EPIRecorder.File":
                diag["status"] = "OVERRIDDEN"
                diag["issues"].append(
                    f"Windows is forcing '.epi' to open with '{prog_id}' via UserChoice."
                )

            if snapshot.get("effective_progid") != "EPIRecorder.File":
                diag["status"] = "BROKEN"
                diag["issues"].append(
                    r"Registry key '.epi' is not mapped to EPIRecorder.File in HKCU or HKLM."
                )

            cmd = snapshot.get("registered_command")
            if cmd:
                m2 = _re.search(r'"([^"]+)"', cmd)
                if m2 and not Path(m2.group(1)).exists():
                    diag["status"] = "BROKEN"
                    diag["issues"].append(f"Registered executable does not exist: {m2.group(1)}")
                elif cmd not in _get_compatible_open_commands(snapshot.get("effective_scope")):
                    diag["status"] = "BROKEN"
                    diag["issues"].append("Registered open command does not match the current installation.")
            else:
                diag["status"] = "BROKEN"
                diag["issues"].append("Registry key 'EPIRecorder.File' command is missing.")

        except Exception as e:
            diag["status"] = "ERROR"
            diag["issues"].append(f"Diagnostic failed: {e}")

    return diag

def _get_epi_version() -> str:
    try:
        from epi_core import __version__
        return __version__
    except Exception:
        return "unknown"

def _clear_registered() -> None:
    """Remove the registration flag."""
    if _flag_path().exists():
        try:
            _flag_path().unlink()
        except PermissionError:
            # Flag cleanup should never be fatal for diagnostics or tests.
            pass


def register_file_association(silent: bool = False, force: bool = False) -> bool:
    """
    Register .epi as an OS file type so double-clicking opens the viewer.

    For Windows, the packaged installer is the preferred path because it writes
    a stable system-wide HKLM association. This function is still valuable for
    pip installs and repair flows.

    Default registration uses user-level settings; the installer and
    `epi associate --system` use HKLM for permanent Windows ownership.
    Idempotent: skips if already registered unless force=True.

    Args:
        silent: If True, never print or raise on failure.
        force: If True, re-register even if flag file exists.

    Returns:
        True if registration was performed, False if skipped or failed.
    """
    if not force and not _needs_registration():
        return False

    try:
        if sys.platform == "win32":
            register_windows()
            diag = get_association_diagnostics()
            if diag.get("status") != "OK" or diag.get("extension_progid") != "EPIRecorder.File":
                issues = diag.get("issues") or []
                issue_text = "; ".join(str(issue) for issue in issues) if issues else "association is still unhealthy after registration"
                raise RuntimeError(f"Post-registration verification failed: {issue_text}")
        elif sys.platform == "darwin":
            register_macos()
        else:
            register_linux()

        _set_registration_state()

        if not silent:
            print("[OK] .epi file association registered successfully.")
            if sys.platform == "darwin":
                print("   If double-click doesn't work yet on macOS, log out and back in, ")
                print("   or run: killall Finder")
        return True

    except Exception as e:
        if not silent:
            print(f"[WARNING] Could not register file association: {e}")
            print("    Run: epi associate   to retry manually")
        return False


def unregister_file_association(silent: bool = False) -> bool:
    """
    Remove .epi file association from the OS.

    Args:
        silent: If True, never print or raise on failure.

    Returns:
        True if unregistration succeeded, False on failure.
    """
    try:
        if sys.platform == "win32":
            unregister_windows()
        elif sys.platform == "darwin":
            unregister_macos()
        else:
            unregister_linux()

        _clear_registered()

        if not silent:
            print("[OK] .epi file association removed.")
        return True

    except Exception as e:
        if not silent:
            print(f"[WARNING] Could not remove file association: {e}")
        return False


if __name__ == "__main__":
    # Called by self_heal.vbs on every Windows login via:
    #   python.exe -m epi_core.platform.associate
    # Silently re-registers .epi if registry keys are missing.
    register_file_association(silent=True)
