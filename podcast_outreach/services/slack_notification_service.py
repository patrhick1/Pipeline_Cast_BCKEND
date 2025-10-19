"""
Slack notification service for sending alerts about important events.
"""

import os
import logging
from typing import Dict, Optional, Any
from datetime import datetime
from slack_sdk.webhook import WebhookClient
from slack_sdk.errors import SlackApiError

logger = logging.getLogger(__name__)


class SlackNotificationService:
    """Service for sending notifications to Slack via webhook"""

    def __init__(self, webhook_url: Optional[str] = None):
        """
        Initialize Slack notification service.

        Args:
            webhook_url: Slack webhook URL (defaults to env var SLACK_WEBHOOK_URL)
        """
        self.webhook_url = webhook_url or os.getenv('SLACK_WEBHOOK_URL')
        self.client = WebhookClient(self.webhook_url) if self.webhook_url else None

        if not self.webhook_url:
            logger.warning("Slack webhook URL not configured - notifications disabled")

    async def send_payment_notification(
        self,
        amount: int,
        currency: str,
        customer_email: str,
        customer_name: Optional[str] = None,
        plan_type: Optional[str] = None,
        subscription_id: Optional[str] = None,
        invoice_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> bool:
        """
        Send a payment notification to Slack.

        Args:
            amount: Payment amount in cents
            currency: Currency code (e.g., 'usd')
            customer_email: Customer's email address
            customer_name: Customer's full name
            plan_type: Subscription plan type
            subscription_id: Stripe subscription ID
            invoice_id: Stripe invoice ID
            metadata: Additional metadata

        Returns:
            True if notification sent successfully, False otherwise
        """
        if not self.client:
            logger.debug("Slack notifications disabled - skipping payment notification")
            return False

        try:
            # Format amount
            amount_formatted = f"${amount / 100:.2f}"

            # Build the message
            blocks = [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": "💰 New Payment Received!",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*Amount:*\n{amount_formatted} {currency.upper()}"
                        },
                        {
                            "type": "mrkdwn",
                            "text": f"*Customer:*\n{customer_name or customer_email}"
                        }
                    ]
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*Email:*\n{customer_email}"
                        },
                        {
                            "type": "mrkdwn",
                            "text": f"*Plan:*\n{plan_type or 'N/A'}"
                        }
                    ]
                }
            ]

            # Add subscription ID if available
            if subscription_id:
                blocks.append({
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*Subscription ID:*\n`{subscription_id}`"
                        }
                    ]
                })

            # Add invoice link if available
            if invoice_id:
                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"<https://dashboard.stripe.com/invoices/{invoice_id}|View Invoice in Stripe>"
                    }
                })

            # Add timestamp
            blocks.append({
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"Received at {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')}"
                    }
                ]
            })

            # Send the message
            response = self.client.send(
                text=f"New payment: {amount_formatted} from {customer_email}",
                blocks=blocks
            )

            if response.status_code == 200:
                logger.info(f"Slack notification sent for payment from {customer_email}")
                return True
            else:
                logger.error(f"Failed to send Slack notification: {response.status_code}")
                return False

        except SlackApiError as e:
            logger.error(f"Slack API error: {e.response['error']}")
            return False
        except Exception as e:
            logger.error(f"Error sending Slack notification: {str(e)}")
            return False

    async def send_subscription_created_notification(
        self,
        customer_email: str,
        customer_name: Optional[str] = None,
        plan_type: Optional[str] = None,
        subscription_id: Optional[str] = None
    ) -> bool:
        """
        Send a notification when a new subscription is created.

        Args:
            customer_email: Customer's email address
            customer_name: Customer's full name
            plan_type: Subscription plan type
            subscription_id: Stripe subscription ID

        Returns:
            True if notification sent successfully, False otherwise
        """
        if not self.client:
            logger.debug("Slack notifications disabled - skipping subscription notification")
            return False

        try:
            blocks = [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": "🎉 New Subscription Created!",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*Customer:*\n{customer_name or customer_email}"
                        },
                        {
                            "type": "mrkdwn",
                            "text": f"*Plan:*\n{plan_type or 'N/A'}"
                        }
                    ]
                }
            ]

            if subscription_id:
                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"<https://dashboard.stripe.com/subscriptions/{subscription_id}|View Subscription in Stripe>"
                    }
                })

            response = self.client.send(
                text=f"New subscription: {plan_type} for {customer_email}",
                blocks=blocks
            )

            return response.status_code == 200

        except Exception as e:
            logger.error(f"Error sending Slack subscription notification: {str(e)}")
            return False

    async def send_subscription_cancelled_notification(
        self,
        customer_email: str,
        customer_name: Optional[str] = None,
        plan_type: Optional[str] = None,
        subscription_id: Optional[str] = None
    ) -> bool:
        """
        Send a notification when a subscription is cancelled.

        Args:
            customer_email: Customer's email address
            customer_name: Customer's full name
            plan_type: Subscription plan type
            subscription_id: Stripe subscription ID

        Returns:
            True if notification sent successfully, False otherwise
        """
        if not self.client:
            logger.debug("Slack notifications disabled - skipping cancellation notification")
            return False

        try:
            blocks = [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": "⚠️ Subscription Cancelled",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*Customer:*\n{customer_name or customer_email}"
                        },
                        {
                            "type": "mrkdwn",
                            "text": f"*Plan:*\n{plan_type or 'N/A'}"
                        }
                    ]
                }
            ]

            if subscription_id:
                blocks.append({
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"<https://dashboard.stripe.com/subscriptions/{subscription_id}|View Subscription in Stripe>"
                    }
                })

            response = self.client.send(
                text=f"Subscription cancelled: {plan_type} for {customer_email}",
                blocks=blocks
            )

            return response.status_code == 200

        except Exception as e:
            logger.error(f"Error sending Slack cancellation notification: {str(e)}")
            return False

    async def send_custom_notification(
        self,
        title: str,
        message: str,
        fields: Optional[Dict[str, str]] = None,
        emoji: str = "ℹ️"
    ) -> bool:
        """
        Send a custom notification to Slack.

        Args:
            title: Notification title
            message: Notification message
            fields: Optional key-value pairs to display
            emoji: Emoji for the title

        Returns:
            True if notification sent successfully, False otherwise
        """
        if not self.client:
            logger.debug("Slack notifications disabled - skipping custom notification")
            return False

        try:
            blocks = [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": f"{emoji} {title}",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": message
                    }
                }
            ]

            if fields:
                field_list = [
                    {
                        "type": "mrkdwn",
                        "text": f"*{key}:*\n{value}"
                    }
                    for key, value in fields.items()
                ]
                blocks.append({
                    "type": "section",
                    "fields": field_list
                })

            response = self.client.send(text=message, blocks=blocks)
            return response.status_code == 200

        except Exception as e:
            logger.error(f"Error sending custom Slack notification: {str(e)}")
            return False

    async def send_message(self, message: str) -> bool:
        """
        Send a simple text message to Slack (for performance package notifications).

        Args:
            message: Message text (supports markdown)

        Returns:
            True if sent successfully, False otherwise
        """
        if not self.client:
            logger.debug("Slack notifications disabled - skipping message")
            return False

        try:
            response = self.client.send(text=message)
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Error sending Slack message: {str(e)}")
            return False

    async def send_alert(self, message: str) -> bool:
        """
        Send an alert/warning message to Slack (for important notifications).

        Args:
            message: Alert message text (supports markdown)

        Returns:
            True if sent successfully, False otherwise
        """
        if not self.client:
            logger.debug("Slack notifications disabled - skipping alert")
            return False

        try:
            # Format as alert with warning emoji
            blocks = [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": message
                    }
                }
            ]
            response = self.client.send(text=f"⚠️ {message}", blocks=blocks)
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Error sending Slack alert: {str(e)}")
            return False


# Global instance
_slack_service: Optional[SlackNotificationService] = None


def get_slack_service() -> SlackNotificationService:
    """Get the global Slack notification service instance"""
    global _slack_service
    if _slack_service is None:
        _slack_service = SlackNotificationService()
    return _slack_service
