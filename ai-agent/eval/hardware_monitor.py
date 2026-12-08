"""Hardware, RAM, and GPU VRAM telemetry for local Ollama benchmarking."""

from __future__ import annotations

import csv
import ctypes
import io
import json
import os
import platform
import shutil
import subprocess
import urllib.request
from typing import Any, Dict, List, Optional


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_system_memory_info() -> Dict[str, Any]:
    """Read physical RAM usage via Windows GlobalMemoryStatusEx (stdlib ctypes)."""
    if os.name == "nt":
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total_bytes = int(stat.ullTotalPhys)
        avail_bytes = int(stat.ullAvailPhys)
        used_bytes = total_bytes - avail_bytes
        return {
            "ram_total_gib": round(total_bytes / (1024**3), 3),
            "ram_used_gib": round(used_bytes / (1024**3), 3),
            "ram_available_gib": round(avail_bytes / (1024**3), 3),
            "ram_load_percent": int(stat.dwMemoryLoad),
        }
    return {
        "ram_total_gib": None,
        "ram_used_gib": None,
        "ram_available_gib": None,
        "ram_load_percent": None,
    }


def get_ollama_process_ram_mib() -> Optional[float]:
    """Measure total Working Set RAM (MiB) of running ollama* processes via tasklist."""
    if os.name != "nt":
        return None
    try:
        res = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode != 0:
            return None
        total_kb = 0
        reader = csv.reader(io.StringIO(res.stdout))
        for row in reader:
            if len(row) >= 5:
                proc_name = row[0].lower()
                if "ollama" in proc_name or "llama-server" in proc_name:
                    mem_str = "".join(ch for ch in row[4] if ch.isdigit())
                    if mem_str:
                        total_kb += int(mem_str)
        return round(total_kb / 1024.0, 2)
    except Exception:
        return None


def get_gpu_vram_info() -> Dict[str, Any]:
    """Query GPU name and VRAM usage via nvidia-smi."""
    nvsmi = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    if not nvsmi or not os.path.exists(nvsmi):
        return {"gpu_available": False}
    try:
        res = subprocess.run(
            [
                nvsmi,
                "--query-gpu=name,memory.total,memory.used,memory.free,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {"gpu_available": False}
        parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
        return {
            "gpu_available": True,
            "gpu_name": parts[0],
            "vram_total_mib": float(parts[1]),
            "vram_used_mib": float(parts[2]),
            "vram_free_mib": float(parts[3]),
            "driver_version": parts[4] if len(parts) > 4 else None,
        }
    except Exception:
        return {"gpu_available": False}


def get_cpu_name() -> str:
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                return str(name).strip()
        except Exception:
            pass
    return platform.processor() or "Unknown CPU"


def get_ollama_version(base_url: str = "http://127.0.0.1:11434") -> Optional[str]:
    try:
        with urllib.request.urlopen(f"{base_url}/api/version", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("version")
    except Exception:
        return None


def collect_hardware_profile(base_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
    return {
        "os": platform.platform(),
        "cpu_name": get_cpu_name(),
        "logical_cores": os.cpu_count(),
        "system_memory": get_system_memory_info(),
        "gpu": get_gpu_vram_info(),
        "ollama_version": get_ollama_version(base_url),
        "ollama_base_url": base_url,
    }


def summarize_loaded_model_resources(
    model_id: str,
    running_models: List[Dict[str, Any]],
    before_ram: Dict[str, Any],
    during_ram: Dict[str, Any],
    before_proc_mib: Optional[float],
    during_proc_mib: Optional[float],
    before_gpu: Dict[str, Any],
    during_gpu: Dict[str, Any],
) -> Dict[str, Any]:
    """Compute RAM, VRAM, and CPU/GPU/Hybrid placement from Ollama /api/ps + OS/GPU probes."""
    ps_entry = next(
        (m for m in running_models if m.get("name") == model_id or m.get("model") == model_id),
        None,
    )

    ollama_size_bytes = int(ps_entry.get("size", 0) or 0) if ps_entry else None
    ollama_vram_bytes = int(ps_entry.get("size_vram", 0) or 0) if ps_entry else None
    ollama_ram_bytes = (
        max(0, ollama_size_bytes - ollama_vram_bytes)
        if ollama_size_bytes is not None and ollama_vram_bytes is not None
        else None
    )

    execution_mode = "inconnu"
    gpu_offload_pct = None
    if ollama_size_bytes and ollama_vram_bytes is not None:
        gpu_offload_pct = round((ollama_vram_bytes / ollama_size_bytes) * 100.0, 1)
        if ollama_vram_bytes == 0:
            execution_mode = "CPU"
        elif ollama_vram_bytes >= ollama_size_bytes * 0.99:
            execution_mode = "GPU"
        else:
            execution_mode = f"Hybride (GPU {gpu_offload_pct}% / CPU {round(100.0 - gpu_offload_pct, 1)}%)"

    vram_used_during = during_gpu.get("vram_used_mib") if during_gpu.get("gpu_available") else None
    vram_used_before = before_gpu.get("vram_used_mib") if before_gpu.get("gpu_available") else None
    vram_delta_mib = (
        round(max(0.0, vram_used_during - vram_used_before), 2)
        if vram_used_during is not None and vram_used_before is not None
        else None
    )

    proc_ram_delta_mib = (
        round(max(0.0, during_proc_mib - before_proc_mib), 2)
        if during_proc_mib is not None and before_proc_mib is not None
        else None
    )

    sys_ram_delta_gib = (
        round(max(0.0, during_ram["ram_used_gib"] - before_ram["ram_used_gib"]), 3)
        if during_ram.get("ram_used_gib") is not None and before_ram.get("ram_used_gib") is not None
        else None
    )

    return {
        "execution_mode": execution_mode,
        "gpu_offload_percentage": gpu_offload_pct,
        "ollama_ps_total_mib": round(ollama_size_bytes / (1024**2), 2) if ollama_size_bytes is not None else None,
        "ollama_ps_vram_mib": round(ollama_vram_bytes / (1024**2), 2) if ollama_vram_bytes is not None else None,
        "ollama_ps_ram_mib": round(ollama_ram_bytes / (1024**2), 2) if ollama_ram_bytes is not None else None,
        "ollama_process_ram_before_mib": before_proc_mib,
        "ollama_process_ram_during_mib": during_proc_mib,
        "ollama_process_ram_delta_mib": proc_ram_delta_mib,
        "system_ram_used_before_gib": before_ram.get("ram_used_gib"),
        "system_ram_used_during_gib": during_ram.get("ram_used_gib"),
        "system_ram_delta_gib": sys_ram_delta_gib,
        "gpu_vram_before_mib": vram_used_before,
        "gpu_vram_during_mib": vram_used_during,
        "gpu_vram_delta_mib": vram_delta_mib,
        "gpu_vram_total_mib": during_gpu.get("vram_total_mib"),
        "measurement_method": (
            "Mesure combinée : Ollama /api/ps (size & size_vram en octets), "
            "tasklist Working Set des processus ollama* (MiB), GlobalMemoryStatusEx (RAM système GiB), "
            "et nvidia-smi --query-gpu=memory.used (VRAM MiB) avant/pendant chargement."
        ),
    }
