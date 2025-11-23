# podcast_outreach/services/scheduler/task_scheduler.py

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Callable, Optional, Any
from dataclasses import dataclass
from enum import Enum

from podcast_outreach.services.tasks.manager import TaskManager
from podcast_outreach.services.database_service import DatabaseService
from podcast_outreach.services.scheduler.follow_up_sender import send_scheduled_follow_ups
from podcast_outreach.services.scheduler.smart_sender import run_smart_send_for_campaigns
from podcast_outreach.services.scheduler.scheduled_draft_sender import ScheduledDraftSender
from podcast_outreach.config import IS_PRODUCTION

logger = logging.getLogger(__name__)

class ScheduleType(Enum):
    INTERVAL = "interval"
    DAILY = "daily"
    WEEKLY = "weekly"

@dataclass
class ScheduledTask:
    name: str
    task_function: Callable
    schedule_type: ScheduleType
    interval_seconds: Optional[int] = None
    time_of_day: Optional[str] = None  # Format: "HH:MM"
    day_of_week: Optional[int] = None  # 0=Monday, 6=Sunday
    last_run: Optional[datetime] = None
    enabled: bool = True

class TaskScheduler:
    """
    Centralized scheduler for background tasks with different scheduling patterns.
    Provides automated execution of periodic processes without manual triggers.
    """
    
    def __init__(self, task_manager: TaskManager):
        self.task_manager = task_manager
        self.scheduled_tasks: Dict[str, ScheduledTask] = {}
        self.running = False
        self.scheduler_task: Optional[asyncio.Task] = None
        
        # Track running tasks to prevent concurrent execution
        self.running_tasks: Dict[str, asyncio.Task] = {}
        
        # Semaphores for controlling concurrent execution per task type
        self.task_semaphores: Dict[str, asyncio.Semaphore] = {
            'ai_description_completion': asyncio.Semaphore(1),  # Only 1 concurrent
            'vetting_pipeline': asyncio.Semaphore(1),           # Only 1 concurrent
            'enrichment_pipeline': asyncio.Semaphore(1),        # Only 1 concurrent
            'transcription_pipeline': asyncio.Semaphore(2),     # Max 2 concurrent (DEPRECATED)
            'auto_queue_transcription_jobs': asyncio.Semaphore(1), # Only 1 concurrent (NEW)
            'embedding_generation_pipeline': asyncio.Semaphore(1), # Only 1 concurrent
            'episode_sync': asyncio.Semaphore(1),               # Only 1 concurrent
            'qualitative_assessment': asyncio.Semaphore(1),     # Only 1 concurrent
            'workflow_health_check': asyncio.Semaphore(1),      # Only 1 concurrent
            'match_notifications_morning': asyncio.Semaphore(1), # Only 1 concurrent
            'match_notifications_afternoon': asyncio.Semaphore(1), # Only 1 concurrent
            'check_expired_subscriptions': asyncio.Semaphore(1),  # Only 1 concurrent
            'scheduled_draft_sender': asyncio.Semaphore(1),     # Only 1 concurrent
            'weekly_analytics_report': asyncio.Semaphore(1),    # Only 1 concurrent
            'performance_package_monitor': asyncio.Semaphore(1), # Only 1 concurrent
            'bulk_email_verification': asyncio.Semaphore(1),    # Only 1 concurrent
            'retry_pending_verification_pitches': asyncio.Semaphore(1), # Only 1 concurrent
            'reset_campaign_account_counters': asyncio.Semaphore(1), # Only 1 concurrent
            'episode_analysis_pipeline': asyncio.Semaphore(1)  # Only 1 concurrent
        }
        
        logger.info("TaskScheduler initialized with concurrency controls")
    
    def register_task(self, scheduled_task: ScheduledTask):
        """Register a task for automated scheduling"""
        self.scheduled_tasks[scheduled_task.name] = scheduled_task
        logger.info(f"Registered scheduled task: {scheduled_task.name}")
    
    def register_default_tasks(self):
        """Register the default set of automated background tasks"""
        
        # DEPRECATED: Transcription pipeline - now handled by Google Cloud job
        # Kept for reference but disabled - GC job picks up from transcription_jobs table
        # self.register_task(ScheduledTask(
        #     name="transcription_pipeline",
        #     task_function=self._run_transcription_pipeline,
        #     schedule_type=ScheduleType.INTERVAL,
        #     interval_seconds=30 * 60  # 30 minutes
        # ))

        # Auto-queue transcription jobs - every hour
        # Creates pending jobs in transcription_jobs table for Google Cloud to process
        # Priority-based: campaign-blocking episodes first, then recent episodes
        self.register_task(ScheduledTask(
            name="auto_queue_transcription_jobs",
            task_function=self._run_auto_queue_transcription_jobs,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=60 * 60  # 1 hour
        ))

        # Embedding generation pipeline - every 30 minutes
        self.register_task(ScheduledTask(
            name="embedding_generation_pipeline",
            task_function=self._run_embedding_generation_pipeline,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=30 * 60  # 30 minutes
        ))

        # Episode analysis pipeline - every 15 minutes
        # Runs quality analysis on transcribed episodes for vetting
        self.register_task(ScheduledTask(
            name="episode_analysis_pipeline",
            task_function=self._run_episode_analysis_pipeline,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=15 * 60  # 15 minutes
        ))

        # Vetting pipeline - every 15 minutes
        self.register_task(ScheduledTask(
            name="vetting_pipeline",
            task_function=self._run_vetting_pipeline,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=15 * 60  # 15 minutes
        ))
        
        # Episode sync - daily at 02:00 (priority query handles frequency per podcast)
        # With priority scoring: new podcasts (immediate), active campaigns (monthly), others (quarterly)
        self.register_task(ScheduledTask(
            name="episode_sync",
            task_function=self._run_episode_sync,
            schedule_type=ScheduleType.DAILY,
            time_of_day="02:00"
        ))
        
        # Full enrichment pipeline - every 6 hours (optimized from daily)
        self.register_task(ScheduledTask(
            name="enrichment_pipeline",
            task_function=self._run_enrichment_pipeline,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=6 * 60 * 60  # Every 6 hours
        ))

        # ========================================================================
        # Email Verification Tasks - Based on podcast_contact_verifier.md v2.5
        # ========================================================================
        # Bulk email verification - every 2 hours (OPTIMIZED from daily)
        # Processes queued emails in batches using Kickbox bulk API
        # More frequent runs = lower inline verification costs + faster match creation
        self.register_task(ScheduledTask(
            name="bulk_email_verification",
            task_function=self._run_bulk_email_verification,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=2 * 60 * 60,  # Every 2 hours (was: daily)
            enabled=True
        ))

        # Retry pending verification pitches - every 3 hours
        # Runs offset from bulk verification to allow processing time
        self.register_task(ScheduledTask(
            name="retry_pending_verification_pitches",
            task_function=self._run_retry_pending_verification,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=3 * 60 * 60,  # Every 3 hours (was: daily)
            enabled=True
        ))
        # ========================================================================

        # Campaign email account counter reset - every hour
        # Resets daily send counters for accounts where last_daily_reset is not today
        self.register_task(ScheduledTask(
            name="reset_campaign_account_counters",
            task_function=self._reset_campaign_account_counters,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=60 * 60,  # Every hour
            enabled=True
        ))

        # Qualitative match assessment - every 2 hours
        self.register_task(ScheduledTask(
            name="qualitative_assessment",
            task_function=self._run_qualitative_assessment,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=2 * 60 * 60  # 2 hours
        ))
        
        # AI description completion - every 10 minutes
        self.register_task(ScheduledTask(
            name="ai_description_completion",
            task_function=self._run_ai_description_completion,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=10 * 60  # 10 minutes
        ))
        
        # Workflow health check - every 30 minutes
        self.register_task(ScheduledTask(
            name="workflow_health_check",
            task_function=self._run_workflow_health_check,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=30 * 60  # 30 minutes
        ))
        
        # Automated campaign discovery - every 30 minutes
        self.register_task(ScheduledTask(
            name="automated_campaign_discovery",
            task_function=self._run_automated_discovery,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=30 * 60  # 30 minutes
        ))
        
        # Daily reset of weekly counts - checks and resets any profile older than 7 days
        self.register_task(ScheduledTask(
            name="reset_all_weekly_counts",
            task_function=self._reset_all_weekly_counts,
            schedule_type=ScheduleType.DAILY,
            time_of_day="00:00"  # Run at midnight daily
        ))
        
        # Daily health check for weekly reset system
        self.register_task(ScheduledTask(
            name="weekly_reset_health_check",
            task_function=self._check_weekly_reset_health,
            schedule_type=ScheduleType.DAILY,
            time_of_day="10:00"  # 10 AM UTC daily
        ))
        
        # Match notification emails - twice daily at 9am and 3pm
        self.register_task(ScheduledTask(
            name="match_notifications_morning",
            task_function=self._run_match_notifications,
            schedule_type=ScheduleType.DAILY,
            time_of_day="09:00"  # 9 AM UTC
        ))
        
        self.register_task(ScheduledTask(
            name="match_notifications_afternoon",
            task_function=self._run_match_notifications,
            schedule_type=ScheduleType.DAILY,
            time_of_day="15:00"  # 3 PM UTC
        ))

        # Pitch follow-up sender - every 5 minutes
        self.register_task(ScheduledTask(
            name="send_scheduled_follow_ups",
            task_function=self._run_send_scheduled_follow_ups,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=5 * 60  # 5 minutes
        ))

        # Smart Send pitch sender - every 15 minutes
        self.register_task(ScheduledTask(
            name="smart_send_campaigns",
            task_function=self._run_smart_send_for_campaigns,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=15 * 60  # 15 minutes
        ))
        
        # Subscription expiration check - daily at 01:00
        self.register_task(ScheduledTask(
            name="check_expired_subscriptions",
            task_function=self._check_expired_subscriptions,
            schedule_type=ScheduleType.DAILY,
            time_of_day="01:00"  # 1 AM UTC
        ))

        # Scheduled draft sender - every 1 minute
        self.register_task(ScheduledTask(
            name="scheduled_draft_sender",
            task_function=self._run_scheduled_draft_sender,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=60  # 1 minute
        ))

        # Weekly analytics report - every Monday at 14:00 UTC (9 AM CT)
        self.register_task(ScheduledTask(
            name="weekly_analytics_report",
            task_function=self._run_weekly_analytics_report,
            schedule_type=ScheduleType.WEEKLY,
            day_of_week=0,        # Monday
            time_of_day="14:00"   # 14:00 UTC = 9:00 AM CT (during DST) / 8:00 AM CT (standard)
        ))

        # Performance package monitoring - daily at 09:00 UTC
        self.register_task(ScheduledTask(
            name="performance_package_monitor",
            task_function=self._run_performance_package_monitor,
            schedule_type=ScheduleType.DAILY,
            time_of_day="09:00"  # 9 AM UTC daily
        ))

        # Host Review Lock Cleanup - removes stale locks from concurrent review system
        self.register_task(ScheduledTask(
            name="host_review_lock_cleanup",
            task_function=self._run_host_review_lock_cleanup,
            schedule_type=ScheduleType.INTERVAL,
            interval_seconds=60  # Every minute
        ))

        logger.info(f"Registered {len(self.scheduled_tasks)} default background tasks")
    
    async def start(self):
        """Start the scheduler (now runs in both dev and production)"""
        if self.running:
            logger.warning("TaskScheduler is already running")
            return

        self.running = True
        try:
            loop = asyncio.get_running_loop()
            self.scheduler_task = loop.create_task(self._scheduler_loop())
        except RuntimeError:
            logger.error("No running event loop to start scheduler")
            self.running = False
            return
        logger.info("TaskScheduler started in production mode")
    
    async def stop(self):
        """Stop the scheduler"""
        self.running = False
        if self.scheduler_task:
            self.scheduler_task.cancel()
            try:
                await self.scheduler_task
            except asyncio.CancelledError:
                pass
        logger.info("TaskScheduler stopped")
    
    async def _scheduler_loop(self):
        """Main scheduler loop with concurrency controls (runs in both dev and production)"""
        while self.running:
            try:
                current_time = datetime.now()
                
                for task_name, scheduled_task in self.scheduled_tasks.items():
                    if not scheduled_task.enabled:
                        continue
                    
                    if self._should_run_task(scheduled_task, current_time):
                        # Check if task is already running
                        if task_name in self.running_tasks and not self.running_tasks[task_name].done():
                            logger.info(f"Task {task_name} is already running, skipping this cycle")
                            continue
                        
                        # Check semaphore availability
                        semaphore = self.task_semaphores.get(task_name)
                        if semaphore and semaphore.locked():
                            logger.info(f"Max concurrent {task_name} tasks reached, skipping")
                            continue
                        
                        logger.info(f"Triggering scheduled task: {task_name}")
                        
                        # Create task with semaphore protection
                        if semaphore:
                            self.running_tasks[task_name] = asyncio.create_task(
                                self._run_task_with_semaphore(scheduled_task, semaphore, current_time)
                            )
                        else:
                            self.running_tasks[task_name] = asyncio.create_task(
                                self._run_task(scheduled_task, current_time)
                            )
                
                # Sleep for 60 seconds before next check
                await asyncio.sleep(60)
                
            except Exception as e:
                logger.error(f"Error in scheduler loop: {e}", exc_info=True)
                await asyncio.sleep(60)
    
    async def _run_task_with_semaphore(self, scheduled_task: ScheduledTask, semaphore: asyncio.Semaphore, current_time: datetime):
        """Run a task with semaphore protection"""
        async with semaphore:
            await self._run_task(scheduled_task, current_time)
    
    async def _run_task(self, scheduled_task: ScheduledTask, current_time: datetime):
        """Run a scheduled task"""
        try:
            await scheduled_task.task_function()
            scheduled_task.last_run = current_time
        except Exception as e:
            logger.error(f"Error running scheduled task {scheduled_task.name}: {e}", exc_info=True)
    
    def _should_run_task(self, task: ScheduledTask, current_time: datetime) -> bool:
        """Determine if a task should run based on its schedule"""
        if task.schedule_type == ScheduleType.INTERVAL:
            if task.last_run is None:
                return True
            
            elapsed = (current_time - task.last_run).total_seconds()
            return elapsed >= task.interval_seconds
        
        elif task.schedule_type == ScheduleType.DAILY:
            if task.last_run is None:
                return self._is_time_to_run_daily(task, current_time)
            
            # Check if it's a new day and the right time
            if current_time.date() > task.last_run.date():
                return self._is_time_to_run_daily(task, current_time)
            
            return False
        
        elif task.schedule_type == ScheduleType.WEEKLY:
            if task.last_run is None:
                return self._is_time_to_run_weekly(task, current_time)
            
            # Check if it's the right day and time, and hasn't run this week
            days_since_last = (current_time - task.last_run).days
            if days_since_last >= 7:
                return self._is_time_to_run_weekly(task, current_time)
            
            return False
        
        return False
    
    def _is_time_to_run_daily(self, task: ScheduledTask, current_time: datetime) -> bool:
        """Check if it's the right time of day to run a daily task"""
        if not task.time_of_day:
            return False
        
        target_hour, target_minute = map(int, task.time_of_day.split(':'))
        return (current_time.hour == target_hour and 
                current_time.minute == target_minute)
    
    def _is_time_to_run_weekly(self, task: ScheduledTask, current_time: datetime) -> bool:
        """Check if it's the right day and time to run a weekly task"""
        if task.day_of_week is None or not task.time_of_day:
            return False
        
        # Check day of week (0=Monday, 6=Sunday)
        if current_time.weekday() != task.day_of_week:
            return False
        
        return self._is_time_to_run_daily(task, current_time)
    
    # Task execution methods that interface with TaskManager

    # DEPRECATED: Old transcription pipeline - now handled by Google Cloud
    # async def _run_transcription_pipeline(self):
    #     """Run transcription pipeline"""
    #     task_id = f"scheduled_transcription_{int(datetime.now().timestamp())}"
    #     self.task_manager.start_task(task_id, "scheduled_transcription_pipeline")
    #     self.task_manager.run_transcription(task_id)

    async def _run_auto_queue_transcription_jobs(self):
        """
        Auto-queue transcription jobs to the database for Google Cloud to process.

        Creates pending jobs in transcription_jobs table based on priority:
        - TIER 1: Episodes blocking enrichment completion (highest priority)
        - TIER 2: Episodes needed for AI description generation
        - TIER 3: Other campaign-relevant episodes
        - TIER 4: Non-campaign episodes

        Batch size: 50 episodes per run (hourly)
        GC job automatically picks up pending jobs from the table.
        """
        try:
            from podcast_outreach.database.connection import get_db_pool

            logger.info("Starting auto-queue transcription jobs task")

            pool = await get_db_pool()
            async with pool.acquire() as conn:
                # Find episodes needing transcription (same logic as auto_queue_transcription_jobs.py)
                episodes = await conn.fetch("""
                    WITH campaign_media AS (
                        SELECT DISTINCT
                            cmd.media_id,
                            -- Calculate priority tier dynamically from existing fields
                            CASE
                                -- TIER 1: Blocking enrichment (highest priority)
                                WHEN cmd.enrichment_status IN ('pending', 'in_progress') THEN 1

                                -- TIER 2: Enrichment done, vetting pending, needs ai_description
                                WHEN cmd.enrichment_status = 'completed'
                                    AND cmd.vetting_status = 'pending'
                                    AND NOT EXISTS (
                                        SELECT 1 FROM media m
                                        WHERE m.media_id = cmd.media_id
                                        AND m.ai_description IS NOT NULL
                                        AND m.ai_description != ''
                                    ) THEN 2

                                -- TIER 3: Other campaign-relevant media
                                ELSE 3
                            END as priority_tier
                        FROM campaign_media_discoveries cmd
                        WHERE cmd.created_at >= NOW() - INTERVAL '90 days'  -- Active campaigns only
                    )
                    SELECT
                        e.episode_id,
                        e.title,
                        e.media_id,
                        COALESCE(cm.priority_tier, 4) as priority_tier
                    FROM episodes e
                    LEFT JOIN campaign_media cm ON e.media_id = cm.media_id
                    WHERE e.transcribe = TRUE
                      AND (e.transcript IS NULL OR e.transcript = '')
                      AND (e.direct_audio_url IS NOT NULL OR e.episode_url IS NOT NULL)
                      AND NOT EXISTS (
                          SELECT 1 FROM transcription_jobs tj
                          WHERE tj.episode_id = e.episode_id
                            AND tj.status IN ('pending', 'processing')
                      )
                    ORDER BY
                        COALESCE(cm.priority_tier, 4) ASC,  -- Lower tier = higher priority
                        e.publish_date DESC NULLS LAST,      -- Within tier, prefer recent
                        e.episode_id DESC                     -- Tie-breaker
                    LIMIT 50
                """)

                if not episodes:
                    logger.info("No episodes need transcription queueing right now")
                    return

                # Create jobs in transcription_jobs table
                jobs_created = 0
                for episode in episodes:
                    try:
                        await conn.execute("""
                            INSERT INTO transcription_jobs (episode_id, status, created_at)
                            VALUES ($1, 'pending', NOW())
                            ON CONFLICT (episode_id) WHERE status IN ('pending', 'processing')
                            DO NOTHING
                        """, episode['episode_id'])
                        jobs_created += 1
                    except Exception as e:
                        logger.error(f"Failed to queue episode {episode['episode_id']}: {e}")

                logger.info(
                    f"Auto-queue transcription complete: {jobs_created} jobs created "
                    f"from {len(episodes)} candidates. GC job will process them."
                )

        except Exception as e:
            logger.error(f"Error in auto-queue transcription jobs: {e}", exc_info=True)

    async def _run_embedding_generation_pipeline(self):
        """Run embedding generation pipeline"""
        task_id = f"scheduled_embedding_gen_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_embedding_generation")
        self.task_manager.run_embedding_generation(task_id, batch_size=20)

    async def _run_vetting_pipeline(self):
        """Run vetting pipeline"""
        task_id = f"scheduled_vetting_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_vetting_pipeline")
        self.task_manager.run_vetting_pipeline(task_id)
    
    async def _run_episode_sync(self):
        """Run episode sync"""
        task_id = f"scheduled_episode_sync_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_episode_sync")
        self.task_manager.run_episode_sync(task_id)
    
    async def _run_enrichment_pipeline(self):
        """Run enrichment pipeline"""
        task_id = f"scheduled_enrichment_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_enrichment_pipeline")
        self.task_manager.run_enrichment_pipeline(task_id)

    async def _run_episode_analysis_pipeline(self):
        """Run episode analysis pipeline for transcribed episodes"""
        import subprocess
        import os
        try:
            logger.info("Starting scheduled episode analysis pipeline")

            # Get path to auto-analysis script
            script_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
                'auto_analyze_transcribed_episodes.py'
            )

            # Get path to Python executable
            python_exe = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
                'venv', 'Scripts', 'python.exe'
            )

            # Run the script
            result = subprocess.run(
                [python_exe, script_path],
                capture_output=True,
                text=True,
                timeout=600  # 10 minute timeout
            )

            if result.returncode == 0:
                logger.info(f"Episode analysis pipeline completed successfully")
                # Log summary from output
                for line in result.stdout.split('\n'):
                    if 'Analyzed successfully:' in line or 'Failed:' in line:
                        logger.info(f"  {line.strip()}")
            else:
                logger.error(f"Episode analysis pipeline failed: {result.stderr}")
        except Exception as e:
            logger.error(f"Episode analysis pipeline task failed: {e}", exc_info=True)

    # ========================================================================
    # Email Verification Task Methods
    # Based on: podcast_contact_verifier.md v2.5
    # ========================================================================
    async def _run_bulk_email_verification(self):
        """Run bulk email verification for queued emails"""
        from podcast_outreach.tasks.bulk_email_verification import process_bulk_verification_queue
        try:
            logger.info("Starting scheduled bulk email verification task")
            result = await process_bulk_verification_queue()
            logger.info(f"Bulk email verification completed: {result}")
        except Exception as e:
            logger.error(f"Bulk email verification task failed: {e}", exc_info=True)

    async def _run_retry_pending_verification(self):
        """Retry pitches that were pending email verification"""
        from podcast_outreach.tasks.bulk_email_verification import retry_pending_verification_pitches
        try:
            logger.info("Starting retry pending verification task")
            result = await retry_pending_verification_pitches()
            logger.info(f"Retry pending verification completed: {result}")
        except Exception as e:
            logger.error(f"Retry pending verification task failed: {e}", exc_info=True)
    # ========================================================================

    async def _reset_campaign_account_counters(self):
        """Reset daily send counters for campaign email accounts"""
        from podcast_outreach.database.queries import campaign_email_accounts as cea_queries
        try:
            logger.info("Starting campaign email account counter reset")
            rows_reset = await cea_queries.reset_campaign_account_daily_counters()
            logger.info(f"Campaign account counter reset completed: {rows_reset} accounts reset")
        except Exception as e:
            logger.error(f"Campaign account counter reset failed: {e}", exc_info=True)

    async def _run_qualitative_assessment(self):
        """Run qualitative match assessment"""
        task_id = f"scheduled_qualitative_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_qualitative_assessment")
        self.task_manager.run_qualitative_match_assessment(task_id)
    
    async def _run_ai_description_completion(self):
        """Complete AI descriptions for enriched media."""
        task_id = f"scheduled_ai_description_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_ai_description_completion")
        self.task_manager.run_ai_description_completion(task_id)
    
    async def _run_workflow_health_check(self):
        """Run workflow health check to detect and fix common issues."""
        task_id = f"scheduled_health_check_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_workflow_health_check")
        self.task_manager.run_workflow_health_check(task_id)
    
    async def _run_automated_discovery(self):
        """Run automated campaign discovery check"""
        # Skip discovery in development environment
        if not IS_PRODUCTION:
            logger.info("Skipping automated discovery - IS_PRODUCTION is False")
            return
            
        task_id = f"scheduled_auto_discovery_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_automated_discovery")
        self.task_manager.run_automated_discovery(task_id)
    
    async def _reset_all_weekly_counts(self):
        """Daily check to reset weekly counts for users whose 7-day cycle has completed"""
        task_id = f"scheduled_weekly_reset_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_weekly_reset")
        self.task_manager.reset_all_weekly_counts(task_id)
    
    async def _check_weekly_reset_health(self):
        """Check health of weekly reset system"""
        task_id = f"scheduled_reset_health_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_reset_health_check")
        self.task_manager.check_weekly_reset_health(task_id)
    
    async def _run_match_notifications(self):
        """Run match notification email checks"""
        try:
            from podcast_outreach.services.match_notification_service import MatchNotificationService
            notification_service = MatchNotificationService()
            await notification_service.check_and_send_match_notifications()
            logger.info("Match notification check completed successfully")
        except Exception as e:
            logger.error(f"Error running match notifications: {e}", exc_info=True)

    async def _run_send_scheduled_follow_ups(self):
        """Run the scheduled follow-up sender task."""
        try:
            await send_scheduled_follow_ups()
            logger.info("Scheduled follow-up task completed successfully.")
        except Exception as e:
            logger.error(f"Error running scheduled follow-up task: {e}", exc_info=True)

    async def _run_smart_send_for_campaigns(self):
        """Run the smart send for campaigns task."""
        try:
            await run_smart_send_for_campaigns()
            logger.info("Smart send task completed successfully.")
        except Exception as e:
            logger.error(f"Error running smart send task: {e}", exc_info=True)
    
    async def _check_expired_subscriptions(self):
        """Check for and process expired subscriptions."""
        try:
            from podcast_outreach.services.subscription_expiration_service import subscription_expiration_service
            result = await subscription_expiration_service.check_and_process_expired_subscriptions()
            logger.info(f"Subscription expiration check completed. Processed: {result['processed']}, Errors: {result['errors']}")
            if result['users']:
                logger.info(f"Downgraded users: {', '.join(result['users'])}")
        except Exception as e:
            logger.error(f"Error checking expired subscriptions: {e}", exc_info=True)

    async def _run_scheduled_draft_sender(self):
        """Process and send scheduled drafts."""
        try:
            result = await ScheduledDraftSender.process_scheduled_drafts()
            logger.info(
                f"Scheduled draft processing completed. "
                f"Total: {result['total']}, Sent: {result['sent']}, Failed: {result['failed']}"
            )
        except Exception as e:
            logger.error(f"Error processing scheduled drafts: {e}", exc_info=True)

    async def _run_weekly_analytics_report(self):
        """Generate and send weekly analytics report for paid_premium users."""
        try:
            from podcast_outreach.services.analytics import generate_weekly_report
            await generate_weekly_report()
            logger.info("Weekly analytics report completed successfully.")
        except Exception as e:
            logger.error(f"Error running weekly analytics report: {e}", exc_info=True)

    async def _run_performance_package_monitor(self):
        """Monitor performance packages for deadlines, alerts, and auto-expiration."""
        task_id = f"scheduled_perf_pkg_monitor_{int(datetime.now().timestamp())}"
        self.task_manager.start_task(task_id, "scheduled_performance_package_monitor")
        self.task_manager.run_performance_package_monitor(task_id)

    async def _run_host_review_lock_cleanup(self):
        """Remove expired locks from host review queue (locks inactive for 2+ minutes)."""
        try:
            from podcast_outreach.database.queries import host_review_queue

            expired_count = await host_review_queue.cleanup_expired_locks()

            if expired_count > 0:
                logger.info(f"Host review lock cleanup: removed {expired_count} expired locks")
        except Exception as e:
            logger.error(f"Error in host review lock cleanup: {e}", exc_info=True)

    def get_task_status(self) -> Dict[str, Any]:
        """Get status of all scheduled tasks"""
        return {
            "scheduler_running": self.running,
            "tasks": {
                name: {
                    "enabled": task.enabled,
                    "schedule_type": task.schedule_type.value,
                    "last_run": task.last_run.isoformat() if task.last_run else None,
                    "interval_seconds": task.interval_seconds,
                    "time_of_day": task.time_of_day,
                    "day_of_week": task.day_of_week
                }
                for name, task in self.scheduled_tasks.items()
            }
        }
    
    def enable_task(self, task_name: str):
        """Enable a specific scheduled task"""
        if task_name in self.scheduled_tasks:
            self.scheduled_tasks[task_name].enabled = True
            logger.info(f"Enabled scheduled task: {task_name}")
    
    def disable_task(self, task_name: str):
        """Disable a specific scheduled task"""
        if task_name in self.scheduled_tasks:
            self.scheduled_tasks[task_name].enabled = False
            logger.info(f"Disabled scheduled task: {task_name}")

# Global scheduler instance
scheduler: Optional[TaskScheduler] = None

def get_scheduler() -> Optional[TaskScheduler]:
    """Get the global scheduler instance"""
    return scheduler

def initialize_scheduler(task_manager: TaskManager) -> TaskScheduler:
    """Initialize the global scheduler"""
    global scheduler
    scheduler = TaskScheduler(task_manager)
    # Register default tasks including AI description completion
    scheduler.register_default_tasks()
    return scheduler