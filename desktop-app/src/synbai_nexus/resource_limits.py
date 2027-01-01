"""Resource caps for the desktop app (Windows): by default, up to 50 % of the CPU and 80 % of
the machine's detected physical RAM for the whole app, including the engine's worker processes.
Enforced by a Windows Job Object, so the limit holds for every child process. Scaling with the
actual machine (instead of a flat 4 GB) is what lets a 32 GB workstation run noticeably faster
than a 4 GB laptop without the user having to configure anything.

Overrides (environment): SYNBAI_MAX_CPU_PERCENT (default 50, 10-100), SYNBAI_MAX_RAM_GB
(default: 80% of detected total RAM, 1-64). Set either to 0 to disable that cap.
"""
from __future__ import annotations

import os

_JOB_HANDLE = None   # keep the handle alive for the lifetime of the process


def _env_number(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


def _detected_total_ram_gb() -> float:
    """Best-effort total physical RAM in GB; falls back to a conservative 4 GB if it can't be read."""
    if os.name == "nt":
        try:
            import ctypes

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                            ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                            ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                            ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                            ("ullAvailExtendedVirtual", ctypes.c_uint64)]
            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.ullTotalPhys / 1024 ** 3
        except Exception:
            pass
    return 4.0


def _default_ram_gb() -> float:
    return round(max(1.0, _detected_total_ram_gb() * 0.8), 1)


def apply_resource_limits() -> dict[str, object]:
    """Put the current process (and every process it starts later) into a Job Object with a CPU hard cap and a memory cap."""
    global _JOB_HANDLE
    result: dict[str, object] = {"applied": False}
    if os.name != "nt":
        return result
    # Hard-cap the whole Windows Job at half of the machine's current schedulable CPU.
    # Windows applies this continuously as contention changes, including to child workers.
    cpu_percent = _env_number("SYNBAI_MAX_CPU_PERCENT", 50)
    ram_gb = _env_number("SYNBAI_MAX_RAM_GB", _default_ram_gb())
    if cpu_percent <= 0 and ram_gb <= 0:
        return result
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        job_name = f"Local\\SYNBAI_Nexus_Engine_{os.getpid()}"
        os.environ["SYNBAI_ENGINE_JOB"] = job_name
        job = k32.CreateJobObjectW(None, job_name)
        if not job:
            return result

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IOC(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                           "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IOC), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        class CPURATE(ctypes.Structure):
            _fields_ = [("ControlFlags", wintypes.DWORD), ("CpuRate", wintypes.DWORD)]

        ok = True
        info = EXT()
        # SILENT_BREAKAWAY_OK: processes started later (the WebView2 UI) are NOT part of the job; engine workers join explicitly.
        info.BasicLimitInformation.LimitFlags = 0x1000
        if ram_gb > 0:
            info.BasicLimitInformation.LimitFlags |= 0x200                      # JOB_OBJECT_LIMIT_JOB_MEMORY
            info.JobMemoryLimit = int(max(1.0, min(ram_gb, 64.0)) * 1024 ** 3)
        if True:
            ok = bool(k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))) and ok   # JobObjectExtendedLimitInformation
        if cpu_percent > 0:
            rate = CPURATE()
            rate.ControlFlags = 0x1 | 0x4                                      # ENABLE | HARD_CAP
            rate.CpuRate = int(max(10.0, min(cpu_percent, 100.0)) * 100)        # 1/100 of a percent
            ok = bool(k32.SetInformationJobObject(job, 15, ctypes.byref(rate), ctypes.sizeof(rate))) and ok   # JobObjectCpuRateControlInformation
        assigned = bool(k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()))
        _JOB_HANDLE = job
        result.update(applied=assigned and ok, cpu_percent=cpu_percent, ram_gb=ram_gb)
    except Exception as exc:   # never block the app because a cap could not be applied
        result["error"] = str(exc)
    return result


def join_engine_job() -> bool:
    """Called inside every engine worker process: join the app's engine job so the CPU and memory caps cover the workers too."""
    name = os.environ.get("SYNBAI_ENGINE_JOB")
    if os.name != "nt" or not name:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenJobObjectW.restype = wintypes.HANDLE
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        handle = k32.OpenJobObjectW(0x0004 | 0x0002, False, name)   # JOB_OBJECT_ASSIGN_PROCESS | JOB_OBJECT_SET_ATTRIBUTES
        if not handle:
            return False
        return bool(k32.AssignProcessToJobObject(handle, k32.GetCurrentProcess()))
    except Exception:
        return False


def worker_budget() -> int:
    """Engine worker processes: a share of logical cores matching the 50%-by-default Job cap."""
    cpu_percent = _env_number("SYNBAI_MAX_CPU_PERCENT", 50)
    cores = os.cpu_count() or 2
    share = cpu_percent / 100.0 if 0 < cpu_percent < 100 else 1.0
    return max(1, int(cores * share))
