# podcast_outreach/services/inbox/__init__.py

from .external_booking_assistant import BookingAssistantService, booking_assistant_service, map_classification
from .booking_reply_assistant import BookingReplyAssistant, booking_reply_assistant, generate_pitch_reply

__all__ = [
    # External booking assistant (calls Render API)
    'BookingAssistantService',
    'booking_assistant_service',
    'map_classification',
    # Internal booking reply assistant (LangGraph)
    'BookingReplyAssistant',
    'booking_reply_assistant',
    'generate_pitch_reply'
]