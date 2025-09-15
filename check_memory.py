#!/usr/bin/env python3
"""
Quick memory check script for PodcastGuestLaunch Backend
Shows current memory usage snapshot
"""

import psutil
import os
import sys
from datetime import datetime

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def format_bytes(bytes_value):
    """Convert bytes to human readable format"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_value < 1024.0:
            return f"{bytes_value:.2f} {unit}"
        bytes_value /= 1024.0
    return f"{bytes_value:.2f} PB"


def get_process_tree_memory():
    """Get memory usage of all Python processes"""
    python_processes = []
    total_python_memory = 0

    for proc in psutil.process_iter(['pid', 'name', 'memory_info', 'cmdline']):
        try:
            pinfo = proc.info
            if 'python' in pinfo['name'].lower():
                mem_mb = pinfo['memory_info'].rss / (1024 * 1024)
                total_python_memory += mem_mb

                # Get script name from command line
                cmdline = pinfo.get('cmdline', [])
                script = 'unknown'
                if cmdline and len(cmdline) > 1:
                    for arg in cmdline:
                        if '.py' in arg:
                            script = os.path.basename(arg)
                            break

                python_processes.append({
                    'pid': pinfo['pid'],
                    'script': script,
                    'memory_mb': mem_mb
                })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass

    return python_processes, total_python_memory


def main():
    print("\n" + "="*70)
    print(f"MEMORY USAGE REPORT - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("="*70)

    # System Memory
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()

    print("\n📊 SYSTEM MEMORY")
    print("-" * 40)
    print(f"Total:     {format_bytes(mem.total)}")
    print(f"Available: {format_bytes(mem.available)} ({100 - mem.percent:.1f}%)")
    print(f"Used:      {format_bytes(mem.used)} ({mem.percent:.1f}%)")
    print(f"Free:      {format_bytes(mem.free)}")
    print(f"Swap Used: {format_bytes(swap.used)} ({swap.percent:.1f}%)")

    # Memory usage bar
    bar_length = 50
    filled = int(bar_length * mem.percent / 100)
    bar = '█' * filled + '░' * (bar_length - filled)
    print(f"\nMemory: [{bar}] {mem.percent:.1f}%")

    # Warning levels
    if mem.percent > 90:
        print("⚠️  CRITICAL: Memory usage is very high!")
    elif mem.percent > 75:
        print("⚠️  WARNING: Memory usage is high")
    elif mem.percent > 60:
        print("ℹ️  INFO: Memory usage is moderate")
    else:
        print("✅ Memory usage is normal")

    # Python Processes
    python_procs, total_python = get_process_tree_memory()

    print("\n🐍 PYTHON PROCESSES")
    print("-" * 40)

    if python_procs:
        # Sort by memory usage
        python_procs.sort(key=lambda x: x['memory_mb'], reverse=True)

        print(f"Total Python Memory: {total_python:.2f} MB ({total_python/1024:.2f} GB)")
        print(f"Number of Python Processes: {len(python_procs)}\n")

        print(f"{'PID':<10} {'Script':<30} {'Memory':<15}")
        print("-" * 55)

        for proc in python_procs[:10]:  # Show top 10
            script_name = proc['script'][:28] + ".." if len(proc['script']) > 30 else proc['script']
            print(f"{proc['pid']:<10} {script_name:<30} {proc['memory_mb']:.2f} MB")

        if len(python_procs) > 10:
            print(f"\n... and {len(python_procs) - 10} more Python processes")
    else:
        print("No Python processes found")

    # Current process (this script)
    current_process = psutil.Process()
    current_mem = current_process.memory_info()

    print("\n📍 CURRENT PROCESS")
    print("-" * 40)
    print(f"PID:           {current_process.pid}")
    print(f"Memory (RSS):  {format_bytes(current_mem.rss)}")
    print(f"Memory (VMS):  {format_bytes(current_mem.vms)}")
    print(f"CPU Percent:   {current_process.cpu_percent(interval=1):.1f}%")
    print(f"Threads:       {current_process.num_threads()}")

    # Environment variables related to memory/batch settings
    print("\n⚙️  TRANSCRIPTION SETTINGS")
    print("-" * 40)
    env_vars = [
        'GEMINI_API_CONCURRENCY',
        'MAX_BATCH_SIZE',
        'TRANSCRIPTION_BATCH_SIZE',
        'CHUNK_CONCURRENCY',
        'GLOBAL_TRANSCRIPTION_LIMIT',
        'MAX_CONCURRENT_DOWNLOADS',
        'MEMORY_AWARE_PROCESSING',
        'SEQUENTIAL_MEMORY_THRESHOLD'
    ]

    for var in env_vars:
        value = os.getenv(var, 'not set')
        print(f"{var:<30} = {value}")

    # Quick recommendations
    print("\n💡 RECOMMENDATIONS")
    print("-" * 40)

    if mem.percent > 75:
        print("• Consider reducing batch sizes")
        print("• Lower GEMINI_API_CONCURRENCY")
        print("• Enable MEMORY_AWARE_PROCESSING")
        print("• Restart the application to free memory")
    elif mem.percent > 60:
        print("• Monitor memory usage closely")
        print("• Consider reducing concurrent operations")
    else:
        print("• Memory usage is healthy")
        print("• Current settings appear optimal")

    # Detailed memory breakdown for the main app if running
    for proc in python_procs:
        if 'main.py' in proc['script'] or 'uvicorn' in proc['script']:
            print(f"\n🎯 Main Application Found (PID: {proc['pid']})")
            print(f"   Memory Usage: {proc['memory_mb']:.2f} MB")

            try:
                app_process = psutil.Process(proc['pid'])
                # Get more details
                connections = len(app_process.connections())
                open_files = len(app_process.open_files())

                print(f"   Connections: {connections}")
                print(f"   Open Files: {open_files}")
                print(f"   Status: {app_process.status()}")
            except:
                pass

    print("\n" + "="*70)
    print("Report complete")
    print("="*70 + "\n")


if __name__ == "__main__":
    main()