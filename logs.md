2025-09-12 15:39:15,384 - ai.tracker - INFO - AI Usage: enhanced_vetting_checklist_generation | models/gemini-2.0-flash | Tokens: 1207+397=1604 | Cost: $0.002398 | Time: 2.589s
2025-09-12 15:39:16,745 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:39:19,613 - ai.tracker - INFO - AI Usage: enhanced_vetting_scoring | models/gemini-2.0-flash | Tokens: 3584+723=4307 | Cost: $0.005753 | Time: 3.945s
2025-09-12 15:39:19,668 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enhanced vetting results for discovery 4045: score 47
2025-09-12 15:39:19,694 - matches.enhanced_vetting_orchestrator - INFO - Successfully vetted discovery 4045. Score: 47
2025-09-12 15:39:19,694 - matches.enhanced_vetting_orchestrator - INFO - Published VETTING_COMPLETED event for discovery 4045
2025-09-12 15:39:20,694 - matches.enhanced_vetting_orchestrator - INFO - Vetting discovery_id: 4046 (campaign: 1e0a848e-668c-4ab1-af35-66d6cc705732, media: 48426)
2025-09-12 15:39:20,730 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated vetting status for discovery 4046 to in_progress
2025-09-12 15:39:22,176 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/LnsLvV5xyjufi6gCl/items "HTTP/1.1 200 OK"
2025-09-12 15:39:22,251 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 48428: 540
2025-09-12 15:39:22,307 - podcast_outreach.database.queries.media - INFO - Media 48428 enrichment data updated.
2025-09-12 15:39:23,559 - ai.tracker - INFO - AI Usage: enhanced_vetting_checklist_generation | models/gemini-2.0-flash | Tokens: 1207+387=1594 | Cost: $0.002368 | Time: 2.666s
2025-09-12 15:39:24,176 - ai.tracker - INFO - AI Usage: podcast_description_generation | gemini-2.0-flash | Tokens: 470+195=665 | Cost: $0.000125 | Time: 1.393s | Media: 48428
2025-09-12 15:39:24,251 - podcast_outreach.database.queries.media - INFO - Updated AI description for media 48428
2025-09-12 15:39:24,530 - podcast_outreach.database.queries.media - INFO - Media 48428 quality score updated to 2.8496 and episode summaries compiled.
2025-09-12 15:39:24,608 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4049 to completed
2025-09-12 15:39:25,337 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 456+7=463 | Cost: $0.000048 | Time: 0.519s
2025-09-12 15:39:25,393 - podcast_outreach.database.queries.media - INFO - Media 48428 enrichment data updated.
2025-09-12 15:39:25,572 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4050 to in_progress
2025-09-12 15:39:25,623 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 48429
2025-09-12 15:39:28,898 - ai.tracker - INFO - AI Usage: enhanced_vetting_scoring | models/gemini-2.0-flash | Tokens: 5032+873=5905 | Cost: $0.007651 | Time: 5.137s
2025-09-12 15:39:28,929 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enhanced vetting results for discovery 4046: score 7
2025-09-12 15:39:28,955 - matches.enhanced_vetting_orchestrator - INFO - Successfully vetted discovery 4046. Score: 7
2025-09-12 15:39:28,955 - matches.enhanced_vetting_orchestrator - INFO - Published VETTING_COMPLETED event for discovery 4046
2025-09-12 15:39:29,956 - matches.enhanced_vetting_orchestrator - INFO - Vetting discovery_id: 4048 (campaign: 1e0a848e-668c-4ab1-af35-66d6cc705732, media: 48427)
2025-09-12 15:39:29,983 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated vetting status for discovery 4048 to in_progress
2025-09-12 15:39:32,772 - ai.tracker - INFO - AI Usage: enhanced_vetting_checklist_generation | models/gemini-2.0-flash | Tokens: 1207+386=1593 | Cost: $0.002365 | Time: 2.506s
2025-09-12 15:39:42,027 - ai.tracker - INFO - AI Usage: enhanced_vetting_scoring | models/gemini-2.0-flash | Tokens: 5181+921=6102 | Cost: $0.007944 | Time: 8.895s
2025-09-12 15:39:42,056 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enhanced vetting results for discovery 4048: score 19
2025-09-12 15:39:42,081 - matches.enhanced_vetting_orchestrator - INFO - Successfully vetted discovery 4048. Score: 19
2025-09-12 15:39:42,082 - matches.enhanced_vetting_orchestrator - INFO - Published VETTING_COMPLETED event for discovery 4048
2025-09-12 15:39:42,082 - matches.enhanced_vetting_orchestrator - INFO - Vetting pipeline completed. Processed: 3, Successful: 3
2025-09-12 15:39:42,082 - business_logic.enrichment_processing - INFO - Enhanced Vetting Orchestrator pipeline completed
2025-09-12 15:39:46,825 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:39:50,720 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 2.196s | Media: 48429
2025-09-12 15:39:50,880 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48429 and person_id 230 with role 'host'.
2025-09-12 15:39:50,988 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48429 and person_id 248 with role 'host'.
2025-09-12 15:39:51,097 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48429 and person_id 233 with role 'host'.
2025-09-12 15:39:51,125 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:39:51,511 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:39:51,534 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:39:52,591 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/CcZwYXaXYyhaBzcDz?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:39:52,619 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/nigQMdCAbybM1E5lH?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:40:01,691 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/ZpQzwvk2OacWIzU2B/items "HTTP/1.1 200 OK"
2025-09-12 15:40:16,909 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:40:24,161 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/NoHth6wUPgu5NUdh7/items "HTTP/1.1 200 OK"
2025-09-12 15:40:24,220 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 48429: 40
2025-09-12 15:40:24,251 - podcast_outreach.database.queries.media - INFO - Media 48429 enrichment data updated.
2025-09-12 15:40:26,135 - ai.tracker - INFO - AI Usage: podcast_description_generation | gemini-2.0-flash | Tokens: 508+179=687 | Cost: $0.000122 | Time: 1.401s | Media: 48429
2025-09-12 15:40:26,163 - podcast_outreach.database.queries.media - INFO - Updated AI description for media 48429
2025-09-12 15:40:26,415 - podcast_outreach.database.queries.media - INFO - Media 48429 quality score updated to 2.8048 and episode summaries compiled.
2025-09-12 15:40:26,483 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4050 to completed
2025-09-12 15:40:27,120 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 444+2=446 | Cost: $0.000045 | Time: 0.387s
2025-09-12 15:40:27,151 - podcast_outreach.database.queries.media - INFO - Media 48429 enrichment data updated.
2025-09-12 15:40:27,302 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4051 to in_progress
2025-09-12 15:40:27,332 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 39700
2025-09-12 15:40:45,084 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 2.042s | Media: 39700
2025-09-12 15:40:45,165 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 39700 and person_id 230 with role 'host'.
2025-09-12 15:40:45,274 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 39700 and person_id 248 with role 'host'.
2025-09-12 15:40:45,385 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 39700 and person_id 233 with role 'host'.
2025-09-12 15:40:45,412 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:40:45,801 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:40:45,860 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:40:46,895 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/M4aGmuR2bTRzkZaIb?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:40:46,949 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/GwlbrO3ZLWghgOq5h?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:40:47,006 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:40:50,789 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/surVlDDN3RuUOjXEg/items "HTTP/1.1 200 OK"
2025-09-12 15:41:17,093 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:41:25,334 - httpx - INFO - HTTP Request: POST https://api.openai.com/v1/embeddings "HTTP/1.1 200 OK"
2025-09-12 15:41:25,390 - ai.tracker - INFO - AI Usage: episode_embedding | text-embedding-ada-002 | Tokens: 931+0=931 | Cost: $0.000931 | Time: 0.903s
2025-09-12 15:41:25,618 - podcast_outreach.scripts.transcribe_episodes - INFO - Episode 23145 transcribed and updated in DB.
2025-09-12 15:41:25,618 - podcast_outreach.scripts.transcribe_episodes - INFO - Published EPISODE_TRANSCRIBED event for episode 23145
2025-09-12 15:41:27,549 - ai.tracker - INFO - AI Usage: episode_analysis | models/gemini-2.0-flash | Tokens: 9717+171=9888 | Cost: $0.010230 | Time: 1.749s | Media: 30081
2025-09-12 15:41:27,664 - podcast_outreach.scripts.transcribe_episodes - INFO - Episode 23145 analysis successful.
2025-09-12 15:41:27,721 - podcast_outreach.scripts.transcribe_episodes - INFO - Media 30081 has enough transcripts. Updating quality score.
2025-09-12 15:41:27,774 - podcast_outreach.scripts.transcribe_episodes - ERROR - Error processing episode 23145 after 3 retries: 1 validation error for EnrichedPodcastProfile
last_enriched_timestamp
  Input should be a valid datetime [type=datetime_type, input_value=None, input_type=NoneType]
    For further information visit https://errors.pydantic.dev/2.11/v/datetime_type
Traceback (most recent call last):
  File "/app/podcast_outreach/scripts/transcribe_episodes.py", line 298, in process_single_episode_with_retry
    profile = EnrichedPodcastProfile(**media_data)
              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/usr/local/lib/python3.11/site-packages/pydantic/main.py", line 253, in __init__
    validated_self = self.__pydantic_validator__.validate_python(data, self_instance=self)
                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
pydantic_core._pydantic_core.ValidationError: 1 validation error for EnrichedPodcastProfile
last_enriched_timestamp
  Input should be a valid datetime [type=datetime_type, input_value=None, input_type=NoneType]
    For further information visit https://errors.pydantic.dev/2.11/v/datetime_type
2025-09-12 15:41:27,838 - podcast_outreach.database.queries.episodes - INFO - Marked episode 23145 as failed_temp with error: Failed after 3 retries: 1 validation error for EnrichedPodcastProfile
last_enriched_timestamp
  Input should be a valid datetime [type=datetime_type, input_value=None, input_type=NoneType]
    For further information visit https://errors.pydantic.dev/2.11/v/datetime_type
2025-09-12 15:41:27,869 - podcast_outreach.scripts.transcribe_episodes - ERROR - Failed to process episode 23145 after all retries
2025-09-12 15:41:29,251 - podcast_outreach.scripts.transcribe_episodes - INFO - --- Processing episode 23147: 'Ep. 471 Roman Cyganov | AI-powered Metaverses with Antix' ---
2025-09-12 15:41:45,512 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/j7jMAZRtwvwTDzIY6/items "HTTP/1.1 200 OK"
2025-09-12 15:41:45,575 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 39700: 840
2025-09-12 15:41:45,602 - podcast_outreach.database.queries.media - INFO - Media 39700 enrichment data updated.
2025-09-12 15:41:47,178 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:41:47,549 - ai.tracker - INFO - AI Usage: podcast_description_generation | gemini-2.0-flash | Tokens: 420+179=599 | Cost: $0.000114 | Time: 1.587s | Media: 39700
2025-09-12 15:41:47,578 - podcast_outreach.database.queries.media - INFO - Updated AI description for media 39700
2025-09-12 15:41:47,684 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4051 to completed
2025-09-12 15:41:48,624 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 449+2=451 | Cost: $0.000046 | Time: 0.740s
2025-09-12 15:41:48,652 - podcast_outreach.database.queries.media - INFO - Media 39700 enrichment data updated.
2025-09-12 15:41:48,800 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4052 to in_progress
2025-09-12 15:41:48,826 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 48430
2025-09-12 15:42:06,983 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 1.757s | Media: 48430
2025-09-12 15:42:07,064 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48430 and person_id 230 with role 'host'.
2025-09-12 15:42:07,188 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48430 and person_id 248 with role 'host'.
2025-09-12 15:42:07,297 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48430 and person_id 233 with role 'host'.
2025-09-12 15:42:07,323 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:42:07,722 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:42:07,824 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:42:08,798 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/OQHuclnpzU8GtNEAy?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:42:08,901 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/jtpngfORaykQstpbg?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:42:13,655 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/CIXd2gbzQVqeUikai/items "HTTP/1.1 200 OK"
2025-09-12 15:42:17,266 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:42:47,351 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:42:51,645 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/wKTH0iGNHjSODX52Q/items "HTTP/1.1 200 OK"
2025-09-12 15:42:51,733 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 48430: 1140
2025-09-12 15:42:51,761 - podcast_outreach.database.queries.media - INFO - Media 48430 enrichment data updated.
2025-09-12 15:42:53,753 - ai.tracker - INFO - AI Usage: podcast_description_generation | gemini-2.0-flash | Tokens: 482+221=703 | Cost: $0.000137 | Time: 1.501s | Media: 48430
2025-09-12 15:42:53,794 - podcast_outreach.database.queries.media - INFO - Updated AI description for media 48430
2025-09-12 15:42:54,019 - podcast_outreach.database.queries.media - INFO - Media 48430 quality score updated to 1.32 and episode summaries compiled.
2025-09-12 15:42:54,075 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4052 to completed
2025-09-12 15:42:54,931 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 447+6=453 | Cost: $0.000047 | Time: 0.528s
2025-09-12 15:42:54,964 - podcast_outreach.database.queries.media - INFO - Media 48430 enrichment data updated.
2025-09-12 15:42:55,189 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4053 to in_progress
2025-09-12 15:42:55,221 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 29376
2025-09-12 15:43:13,263 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 1.886s | Media: 29376
2025-09-12 15:43:13,342 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 29376 and person_id 230 with role 'host'.
2025-09-12 15:43:13,456 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 29376 and person_id 248 with role 'host'.
2025-09-12 15:43:13,561 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 29376 and person_id 233 with role 'host'.
2025-09-12 15:43:13,593 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:43:13,982 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:43:13,999 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:43:15,066 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/1JEWOxdkgNE0QBP9C?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:43:15,077 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/vMSrLrsL7FvEpPi1f?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:43:17,435 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:43:18,938 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/rnoiPBX32g3xiGVGF/items "HTTP/1.1 200 OK"
2025-09-12 15:43:37,027 - httpx - INFO - HTTP Request: POST https://api.openai.com/v1/embeddings "HTTP/1.1 200 OK"
2025-09-12 15:43:37,087 - ai.tracker - INFO - AI Usage: episode_embedding | text-embedding-ada-002 | Tokens: 963+0=963 | Cost: $0.000963 | Time: 0.815s
2025-09-12 15:43:37,253 - podcast_outreach.scripts.transcribe_episodes - INFO - Episode 23147 transcribed and updated in DB.
2025-09-12 15:43:37,253 - podcast_outreach.scripts.transcribe_episodes - INFO - Published EPISODE_TRANSCRIBED event for episode 23147
2025-09-12 15:43:38,973 - ai.tracker - INFO - AI Usage: episode_analysis | models/gemini-2.0-flash | Tokens: 7852+155=8007 | Cost: $0.008317 | Time: 1.608s | Media: 30081
2025-09-12 15:43:39,066 - podcast_outreach.scripts.transcribe_episodes - INFO - Episode 23147 analysis successful.
2025-09-12 15:43:39,121 - podcast_outreach.scripts.transcribe_episodes - INFO - Media 30081 has enough transcripts. Updating quality score.
2025-09-12 15:43:39,178 - podcast_outreach.scripts.transcribe_episodes - WARNING - Error processing episode 23147 (attempt 1): 1 validation error for EnrichedPodcastProfile
last_enriched_timestamp
  Input should be a valid datetime [type=datetime_type, input_value=None, input_type=NoneType]
    For further information visit https://errors.pydantic.dev/2.11/v/datetime_type. Will retry.
2025-09-12 15:43:39,178 - podcast_outreach.scripts.transcribe_episodes - INFO - --- RETRY 1/3 for episode 23147: 'Ep. 471 Roman Cyganov | AI-powered Metaverses with Antix' ---
2025-09-12 15:43:39,179 - podcast_outreach.scripts.transcribe_episodes - INFO - Waiting 60 seconds before retry...
2025-09-12 15:43:47,521 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:43:52,395 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/oU5XQbUXzamjDb0O1/items "HTTP/1.1 200 OK"
2025-09-12 15:43:52,470 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 29376: 1840
2025-09-12 15:43:52,541 - podcast_outreach.database.queries.media - INFO - Media 29376 enrichment data updated.
2025-09-12 15:43:52,723 - business_logic.enhanced_discovery_workflow - INFO - Creating batch for 3 episodes
2025-09-12 15:43:53,771 - media.batch_transcriber - WARNING - Transcription attempt 1 failed for episode 17491: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:43:54,487 - media.batch_transcriber - WARNING - Transcription attempt 1 failed for episode 17492: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:43:55,247 - media.batch_transcriber - WARNING - Transcription attempt 1 failed for episode 17490: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:43:59,688 - media.batch_transcriber - WARNING - Transcription attempt 2 failed for episode 17491: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:44:00,296 - media.batch_transcriber - WARNING - Transcription attempt 2 failed for episode 17492: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:44:00,944 - media.batch_transcriber - WARNING - Transcription attempt 2 failed for episode 17490: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:44:10,481 - media.batch_transcriber - WARNING - Transcription attempt 3 failed for episode 17491: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:44:11,096 - media.batch_transcriber - WARNING - Transcription attempt 3 failed for episode 17492: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:44:11,971 - media.batch_transcriber - WARNING - Transcription attempt 3 failed for episode 17490: stat: path should be string, bytes, os.PathLike or integer, not tuple
2025-09-12 15:44:12,311 - podcast_outreach.database.queries.media - INFO - Media 29376 quality score updated to 27.16 and episode summaries compiled.
2025-09-12 15:44:12,367 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4053 to completed
2025-09-12 15:44:13,326 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 455+2=457 | Cost: $0.000046 | Time: 0.593s
2025-09-12 15:44:13,438 - podcast_outreach.database.queries.media - INFO - Media 29376 enrichment data updated.
2025-09-12 15:44:13,711 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4054 to in_progress
2025-09-12 15:44:13,749 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 48431
2025-09-12 15:44:17,652 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:44:32,922 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 1.868s | Media: 48431
2025-09-12 15:44:33,073 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48431 and person_id 230 with role 'host'.
2025-09-12 15:44:33,190 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48431 and person_id 248 with role 'host'.
2025-09-12 15:44:33,309 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48431 and person_id 233 with role 'host'.
2025-09-12 15:44:33,338 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:44:33,731 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:44:33,767 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:44:34,838 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/tCKyphnRnJqT8Xg2A?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:44:34,845 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/yhEevxbHNAfFlwEIq?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:44:42,205 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/vkFGKie847Ng9iASo/items "HTTP/1.1 200 OK"
2025-09-12 15:44:48,102 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:45:01,637 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/MywQoYkIK4tdjOrKJ/items "HTTP/1.1 200 OK"
2025-09-12 15:45:01,745 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 48431: 40
2025-09-12 15:45:01,834 - podcast_outreach.database.queries.media - INFO - Media 48431 enrichment data updated.
2025-09-12 15:45:03,856 - ai.tracker - INFO - AI Usage: podcast_description_generation | gemini-2.0-flash | Tokens: 617+185=802 | Cost: $0.000136 | Time: 1.470s | Media: 48431
2025-09-12 15:45:03,931 - podcast_outreach.database.queries.media - INFO - Updated AI description for media 48431
2025-09-12 15:45:04,275 - podcast_outreach.database.queries.media - INFO - Media 48431 quality score updated to 5.202400000000001 and episode summaries compiled.
2025-09-12 15:45:04,372 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4054 to completed
2025-09-12 15:45:05,154 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 444+4=448 | Cost: $0.000046 | Time: 0.453s
2025-09-12 15:45:05,191 - podcast_outreach.database.queries.media - INFO - Media 48431 enrichment data updated.
2025-09-12 15:45:05,363 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4055 to in_progress
2025-09-12 15:45:05,391 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 166
2025-09-12 15:45:21,450 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 1.952s | Media: 166
2025-09-12 15:45:21,543 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 166 and person_id 230 with role 'host'.
2025-09-12 15:45:21,671 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 166 and person_id 248 with role 'host'.
2025-09-12 15:45:21,794 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 166 and person_id 233 with role 'host'.
2025-09-12 15:45:21,827 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:45:22,235 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:45:22,266 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:45:23,331 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/diJyabfvY18xdScp5?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:45:23,348 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/AdKZuqaoeKEQI7ysP?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:45:23,729 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:45:28,220 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/1zTm9EUIqMwPRzSDj/items "HTTP/1.1 200 OK"
2025-09-12 15:45:53,833 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:46:21,982 - httpx - INFO - HTTP Request: POST https://api.openai.com/v1/embeddings "HTTP/1.1 200 OK"
2025-09-12 15:46:22,046 - ai.tracker - INFO - AI Usage: episode_embedding | text-embedding-ada-002 | Tokens: 1038+0=1038 | Cost: $0.001038 | Time: 0.316s
2025-09-12 15:46:22,262 - podcast_outreach.scripts.transcribe_episodes - INFO - Episode 23147 transcribed and updated in DB.
2025-09-12 15:46:22,263 - podcast_outreach.scripts.transcribe_episodes - INFO - Published EPISODE_TRANSCRIBED event for episode 23147
2025-09-12 15:46:23,676 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/diJyabfvY18xdScp5?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:46:23,927 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:46:24,250 - ai.tracker - INFO - AI Usage: episode_analysis | models/gemini-2.0-flash | Tokens: 7781+172=7953 | Cost: $0.008297 | Time: 1.822s | Media: 30081
2025-09-12 15:46:24,356 - podcast_outreach.scripts.transcribe_episodes - INFO - Episode 23147 analysis successful.
2025-09-12 15:46:24,415 - podcast_outreach.scripts.transcribe_episodes - INFO - Media 30081 has enough transcripts. Updating quality score.
2025-09-12 15:46:24,481 - podcast_outreach.scripts.transcribe_episodes - WARNING - Error processing episode 23147 (attempt 2): 1 validation error for EnrichedPodcastProfile
last_enriched_timestamp
  Input should be a valid datetime [type=datetime_type, input_value=None, input_type=NoneType]
    For further information visit https://errors.pydantic.dev/2.11/v/datetime_type. Will retry.
2025-09-12 15:46:24,481 - podcast_outreach.scripts.transcribe_episodes - INFO - --- RETRY 2/3 for episode 23147: 'Ep. 471 Roman Cyganov | AI-powered Metaverses with Antix' ---
2025-09-12 15:46:24,481 - podcast_outreach.scripts.transcribe_episodes - INFO - Waiting 120 seconds before retry...
2025-09-12 15:46:31,980 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/Hxt1nhTNX7jiwby1v/items "HTTP/1.1 200 OK"
2025-09-12 15:46:32,071 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 166: 3928
2025-09-12 15:46:32,103 - podcast_outreach.database.queries.media - INFO - Media 166 enrichment data updated.
2025-09-12 15:46:32,554 - podcast_outreach.database.queries.media - INFO - Media 166 quality score updated to 31.21080010681152 and episode summaries compiled.
2025-09-12 15:46:32,621 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4055 to completed
2025-09-12 15:46:33,341 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 445+2=447 | Cost: $0.000045 | Time: 0.499s
2025-09-12 15:46:33,372 - podcast_outreach.database.queries.media - INFO - Media 166 enrichment data updated.
2025-09-12 15:46:33,530 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4056 to in_progress
2025-09-12 15:46:33,559 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 48432
2025-09-12 15:46:52,505 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 1.775s | Media: 48432
2025-09-12 15:46:52,598 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48432 and person_id 230 with role 'host'.
2025-09-12 15:46:52,721 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48432 and person_id 248 with role 'host'.
2025-09-12 15:46:52,840 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48432 and person_id 233 with role 'host'.
2025-09-12 15:46:52,869 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:46:53,253 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:46:53,286 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:46:54,018 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:46:54,339 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/OVQmfpPODmUdfGckI?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:46:54,370 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/ETtNeLhFue6rPAr1r?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:47:00,078 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/mJHPfV7wOW1K9tnvD/items "HTTP/1.1 200 OK"
2025-09-12 15:47:24,109 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:47:47,741 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/v88UZG8wc2BnM19hX/items "HTTP/1.1 200 OK"
2025-09-12 15:47:47,801 - podcast_outreach.database.queries.media - INFO - Calculated total_reach for media 48432: 1540
2025-09-12 15:47:47,830 - podcast_outreach.database.queries.media - INFO - Media 48432 enrichment data updated.
2025-09-12 15:47:49,833 - ai.tracker - INFO - AI Usage: podcast_description_generation | gemini-2.0-flash | Tokens: 1025+225=1250 | Cost: $0.000193 | Time: 1.591s | Media: 48432
2025-09-12 15:47:49,861 - podcast_outreach.database.queries.media - INFO - Updated AI description for media 48432
2025-09-12 15:47:50,082 - podcast_outreach.database.queries.media - INFO - Media 48432 quality score updated to 33.007999999999996 and episode summaries compiled.
2025-09-12 15:47:50,139 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4056 to completed
2025-09-12 15:47:50,845 - ai.tracker - INFO - AI Usage: host_extraction | gemini-2.0-flash | Tokens: 446+2=448 | Cost: $0.000045 | Time: 0.442s
2025-09-12 15:47:50,877 - podcast_outreach.database.queries.media - INFO - Media 48432 enrichment data updated.
2025-09-12 15:47:51,036 - podcast_outreach.database.queries.campaign_media_discoveries - INFO - Updated enrichment status for discovery 4057 to in_progress
2025-09-12 15:47:51,064 - business_logic.enhanced_discovery_workflow - INFO - Running basic enrichment for media 48434
2025-09-12 15:47:54,198 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
2025-09-12 15:48:08,731 - ai.tracker - INFO - AI Usage: podcast_info_discovery | models/gemini-2.0-flash | Tokens: 3338+168=3506 | Cost: $0.003842 | Time: 1.857s | Media: 48434
2025-09-12 15:48:08,824 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48434 and person_id 230 with role 'host'.
2025-09-12 15:48:08,949 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48434 and person_id 248 with role 'host'.
2025-09-12 15:48:09,065 - podcast_outreach.database.queries.media - INFO - Ensured link between media_id 48434 and person_id 233 with role 'host'.
2025-09-12 15:48:09,120 - enrichment.social_scraper - WARNING - Could not extract Instagram username from https://linktr.ee/locationsunknown (normalized: https://linktr.ee/locationsunknown)
2025-09-12 15:48:09,567 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~tiktok-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:48:09,568 - httpx - INFO - HTTP Request: POST https://api.apify.com/v2/acts/apidojo~twitter-user-scraper/runs?timeout=120 "HTTP/1.1 201 Created"
2025-09-12 15:48:10,643 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/HjqvvXfe2FeyGbP4g?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:48:10,645 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/actor-runs/sPB66aQWfZ0KufoGn?waitForFinish=999999 "HTTP/1.1 200 OK"
2025-09-12 15:48:18,767 - httpx - INFO - HTTP Request: GET https://api.apify.com/v2/datasets/zoFmqc7vHhipbZPzS/items "HTTP/1.1 200 OK"
2025-09-12 15:48:24,292 - podcast_outreach.database.queries.campaigns - INFO - Campaign updated: 1e0a848e-668c-4ab1-af35-66d6cc705732 with fields: ['auto_discovery_last_heartbeat']
Starting PGL Podcast Backend...
Google service account JSON detected in environment
Configuration:
- PORT: 8000
- IS_PRODUCTION: True
- FRONTEND_ORIGIN: https://www.podcastguestlaunch.com
- Google credentials: Not configured
- Database: Configured
Starting Uvicorn...
2025-09-12 15:48:38,165 - podcast_outreach.integrations.podscan - INFO - PodscanAPIClient initialized.
2025-09-12 15:48:38,223 - podcast_outreach.services.ai.tavily_client - INFO - TavilyClient initialized
2025-09-12 15:48:39,488 - podcast_outreach.services.tasks.manager - INFO - TaskManager initialized.
2025-09-12 15:48:39,634 - podcast_outreach.services.pitches.sender_v2 - INFO - PitchSenderServiceV2 initialized with multi-provider support
2025-09-12 15:48:39,732 - podcast_outreach.services.ai.gemini_client - INFO - GeminiService initialized successfully.
2025-09-12 15:48:39,732 - podcast_outreach.services.ai.gemini_client - INFO - GeminiService initialized successfully.
2025-09-12 15:48:39,791 - podcast_outreach.services.ai.openai_client - INFO - OpenAIService initialized successfully.
2025-09-12 15:48:39,792 - podcast_outreach.services.campaigns.questionnaire_social_processor - INFO - QuestionnaireSocialProcessor initialized
2025-09-12 15:48:39,807 - podcast_outreach.services.email_service - INFO - Email service initialized for from_email: martin@podcastguestlaunch.com
/usr/local/lib/python3.11/site-packages/pydantic/_internal/_config.py:373: UserWarning: Valid config keys have changed in V2:
* 'orm_mode' has been renamed to 'from_attributes'
  warnings.warn(message, UserWarning)
2025-09-12 15:48:40,093 - podcast_outreach.services.ai.gemini_client - INFO - GeminiService initialized successfully.
2025-09-12 15:48:40,108 - podcast_outreach.services.enrichment.social_scraper - INFO - SocialDiscoveryService: ApifyClient initialized successfully.
2025-09-12 15:48:41,072 - podcast_outreach.services.storage_service - INFO - StorageService initialized for bucket 'podcast-guest-launch-storage' in region 'us-east-2'.
2025-09-12 15:48:42,153 - podcast_outreach.services.inbox.booking_assistant - INFO - BookingAssistant client initialized with URL: https://booking-assistant-82xm.onrender.com
Google credentials configured from JSON at /tmp/tmpweqb3ui4.json
DEBUG: Attempting to configure logging...
2025-09-12 15:48:42,205 - logging_config_test - INFO - INFO: Logging configured from logging_config.py.
2025-09-12 15:48:42,207 - podcast_outreach.main - INFO - CORS origins configured: ['https://www.podcastguestlaunch.com']
2025-09-12 15:48:42,566 - uvicorn - INFO - Started server process [1]
2025-09-12 15:48:42,566 - uvicorn - INFO - Waiting for application startup.
2025-09-12 15:48:42,567 - podcast_outreach.main - INFO - Application starting up...
2025-09-12 15:48:42,567 - podcast_outreach.database.connection - INFO - Initializing frontend DB pool using DATABASE_URL (connect_timeout=30s, acquire_timeout=10s)
2025-09-12 15:48:43,103 - podcast_outreach.database.connection - INFO - Frontend database connection pool initialized successfully.
2025-09-12 15:48:43,103 - podcast_outreach.main - INFO - Database connection pool initialized.
2025-09-12 15:48:43,103 - podcast_outreach.database.connection - INFO - Initializing background task DB pool using DATABASE_URL (connect_timeout=60s, acquire_timeout=60s)
2025-09-12 15:48:43,472 - podcast_outreach.database.connection - INFO - Background task database connection pool initialized successfully.
2025-09-12 15:48:43,472 - podcast_outreach.main - INFO - TaskManager initialized.
2025-09-12 15:48:43,473 - podcast_outreach.main - INFO - Event handlers initialized.
2025-09-12 15:48:43,473 - podcast_outreach.main - INFO - Notification service initialized.
2025-09-12 15:48:43,473 - podcast_outreach.main - INFO - Production mode: Implementing 60-second startup delay to prevent memory spikes
2025-09-12 15:48:43,473 - podcast_outreach.main - INFO - Task scheduler initialized, will start after delay.
2025-09-12 15:48:43,473 - podcast_outreach.main - INFO - ENABLE_LLM_TEST_DASHBOARD is false. LLM Test Dashboard routes will not be loaded.
2025-09-12 15:48:43,473 - uvicorn - INFO - Application startup complete.
2025-09-12 15:48:43,473 - uvicorn - INFO - Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)