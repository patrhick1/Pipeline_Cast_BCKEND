# podcast_outreach/api/routers/health.py

from fastapi import APIRouter, Query
import psutil
from datetime import datetime
from podcast_outreach.database.connection import DB_POOL, BACKGROUND_TASK_POOL

router = APIRouter(tags=["General"])

@router.get("/health", summary="Health Check (Detailed)")
async def health_check(detailed: bool = Query(False, description="Include detailed memory and pool stats")):
    """
    Checks if the API is running.

    By default, returns a lightweight response.
    Set ?detailed=true for full memory and connection pool statistics.
    """
    response = {
        "status": "healthy",
        "message": "API is up and running!",
        "timestamp": datetime.utcnow().isoformat(),
    }

    # Only include detailed stats if requested (reduces psutil overhead)
    if detailed:
        # Get memory stats
        memory = psutil.virtual_memory()
        process = psutil.Process()
        process_memory = process.memory_info()

        response["memory"] = {
            "system_percent": round(memory.percent, 1),
            "system_used_gb": round(memory.used / (1024**3), 2),
            "system_available_gb": round(memory.available / (1024**3), 2),
            "process_rss_mb": round(process_memory.rss / (1024**2), 1),
            "process_percent": round(process.memory_percent(), 2),
        }

        # Warn if memory usage is high
        if memory.percent > 80:
            response["status"] = "warning"
            response["warning"] = f"High system memory usage: {memory.percent}%"

        if process_memory.rss > 1.5 * 1024**3:  # 1.5GB
            response["status"] = "warning"
            response["warning"] = f"High process memory: {round(process_memory.rss / (1024**3), 2)}GB"

        # Add pool statistics for monitoring
        if DB_POOL and not DB_POOL._closed:
            response["frontend_pool"] = {
                "size": DB_POOL.get_size(),
                "min_size": DB_POOL.get_min_size(),
                "max_size": DB_POOL.get_max_size(),
                "idle_connections": DB_POOL.get_idle_size(),
            }

        if BACKGROUND_TASK_POOL and not BACKGROUND_TASK_POOL._closed:
            response["background_pool"] = {
                "size": BACKGROUND_TASK_POOL.get_size(),
                "min_size": BACKGROUND_TASK_POOL.get_min_size(),
                "max_size": BACKGROUND_TASK_POOL.get_max_size(),
                "idle_connections": BACKGROUND_TASK_POOL.get_idle_size(),
            }

    return response