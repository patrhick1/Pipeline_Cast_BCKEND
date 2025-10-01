# podcast_outreach/config/email_providers.py

"""
Configuration management for Nylas email provider.
Provides settings and validation for Gmail integration via Nylas.
"""

import os
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class EmailProvider(Enum):
    """Supported email providers."""
    NYLAS = "nylas"


@dataclass
class NylasConfig:
    """Nylas configuration settings."""
    api_key: str
    api_uri: str = "https://api.us.nylas.com"
    webhook_secret: Optional[str] = None
    grant_id: Optional[str] = None  # Default grant ID
    
    @classmethod
    def from_env(cls) -> "NylasConfig":
        """Create config from environment variables."""
        return cls(
            api_key=os.getenv("NYLAS_API_KEY", ""),
            api_uri=os.getenv("NYLAS_API_URI", "https://api.us.nylas.com"),
            webhook_secret=os.getenv("NYLAS_WEBHOOK_SECRET"),
            grant_id=os.getenv("NYLAS_GRANT_ID")
        )
    
    def validate(self) -> List[str]:
        """Validate configuration and return list of errors."""
        errors = []
        if not self.api_key:
            errors.append("NYLAS_API_KEY is required")
        if not self.api_uri:
            errors.append("NYLAS_API_URI is required")
        return errors


@dataclass
class EmailProviderConfig:
    """Email provider configuration (Nylas only)."""
    nylas: Optional[NylasConfig] = None

    @classmethod
    def from_env(cls) -> "EmailProviderConfig":
        """Create config from environment variables."""
        return cls(
            nylas=NylasConfig.from_env() if os.getenv("NYLAS_API_KEY") else None
        )

    def validate(self) -> Dict[str, List[str]]:
        """Validate configuration and return errors."""
        errors = {}

        if self.nylas:
            nylas_errors = self.nylas.validate()
            if nylas_errors:
                errors["nylas"] = nylas_errors
        else:
            errors["config"] = ["Nylas is not configured. Please set NYLAS_API_KEY."]

        return errors

    def is_nylas_available(self) -> bool:
        """Check if Nylas is configured and available."""
        return self.nylas is not None and not self.nylas.validate()


class EmailProviderManager:
    """Manager for Nylas email provider configuration."""

    def __init__(self, config: Optional[EmailProviderConfig] = None):
        self.config = config or EmailProviderConfig.from_env()
        self._validate_config()

    def _validate_config(self):
        """Validate configuration on initialization."""
        errors = self.config.validate()
        if errors:
            logger.warning(f"Nylas configuration errors: {errors}")
            # Don't raise exception, allow graceful degradation

    def is_nylas_configured(self) -> bool:
        """Check if Nylas is properly configured."""
        return self.config.is_nylas_available()

    def get_nylas_config(self) -> Optional[Dict[str, Any]]:
        """Get Nylas configuration."""
        if self.config.nylas:
            return {
                "api_key": self.config.nylas.api_key,
                "api_uri": self.config.nylas.api_uri,
                "webhook_secret": self.config.nylas.webhook_secret,
                "default_grant_id": self.config.nylas.grant_id
            }
        return None

    def require_gmail_connection(self, campaign_data: Dict[str, Any]) -> bool:
        """
        Check if campaign has a Gmail connection via Nylas.

        Args:
            campaign_data: Campaign dictionary

        Returns:
            bool: True if campaign has nylas_grant_id
        """
        return bool(campaign_data.get("nylas_grant_id"))


# Global instance
email_provider_manager = EmailProviderManager()


# Utility functions
def is_nylas_configured() -> bool:
    """Check if Nylas is configured and available."""
    return email_provider_manager.is_nylas_configured()


def get_nylas_config() -> Optional[Dict[str, Any]]:
    """Get Nylas configuration."""
    return email_provider_manager.get_nylas_config()