"""
Public API router for contact form submissions
"""

import logging
import os
from fastapi import APIRouter, HTTPException, status
from podcast_outreach.api.schemas import contact_schemas as schemas
from podcast_outreach.database.queries import contact_submissions
from podcast_outreach.services.email_service import email_service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/public/contact",
    tags=["Contact Form (Public)"]
)


@router.post(
    "/submit",
    response_model=schemas.ContactResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit contact form",
    description="Public endpoint for contact form submissions. Stores submission and sends notification email."
)
async def submit_contact_form(submission: schemas.ContactSubmission):
    """
    Public endpoint for contact form submissions.

    This endpoint:
    1. Validates the submission data
    2. Stores it in the database
    3. Sends an email notification to the support team
    4. Returns a success response

    No authentication required - this is a public endpoint.
    """
    logger.info(f"Received contact form submission from {submission.email} - Category: {submission.category}")

    try:
        # Store submission in database
        submission_data = submission.model_dump()
        created = await contact_submissions.create_contact_submission(submission_data)

        if not created:
            logger.error("Failed to save contact submission to database")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to save submission. Please try again."
            )

        # Send email notification to support team
        try:
            email_sent = await send_support_notification(submission, created['id'])
            if not email_sent:
                logger.warning(f"Failed to send email notification for submission {created['id']}")
                # Don't fail the request if email fails - submission is already saved
        except Exception as email_error:
            logger.exception(f"Error sending support notification: {email_error}")
            # Continue - submission is saved even if email fails

        logger.info(f"Contact form submission {created['id']} processed successfully")

        return schemas.ContactResponse(
            message="Thank you for contacting us! We've received your message and will respond within 24-48 hours.",
            submission_id=created['id']
        )

    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.exception(f"Error processing contact form submission: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while processing your request. Please try again later."
        )


async def send_support_notification(submission: schemas.ContactSubmission, submission_id: int) -> bool:
    """
    Send email notification to support team about new contact form submission

    Args:
        submission: The contact form data
        submission_id: Database ID of the submission

    Returns:
        True if email sent successfully, False otherwise
    """
    try:
        # Get support email from environment or use default
        support_email = os.getenv('EMAIL_SUPPORT_ADDRESS', 'support@podcastguestlaunch.com')

        # Create email subject
        subject = f"New Contact Form: {submission.category} - {submission.subject}"

        # Create HTML email body
        html_body = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <style>
                body {{
                    font-family: Arial, sans-serif;
                    line-height: 1.6;
                    color: #333;
                }}
                .container {{
                    max-width: 600px;
                    margin: 0 auto;
                    padding: 20px;
                }}
                .header {{
                    background-color: #4A90E2;
                    color: white;
                    padding: 20px;
                    border-radius: 5px 5px 0 0;
                }}
                .content {{
                    background-color: #f9f9f9;
                    padding: 20px;
                    border: 1px solid #ddd;
                    border-radius: 0 0 5px 5px;
                }}
                .field {{
                    margin-bottom: 15px;
                }}
                .field-label {{
                    font-weight: bold;
                    color: #555;
                }}
                .field-value {{
                    margin-top: 5px;
                }}
                .message-box {{
                    background-color: white;
                    padding: 15px;
                    border-left: 4px solid #4A90E2;
                    margin-top: 10px;
                }}
                .footer {{
                    margin-top: 20px;
                    padding-top: 20px;
                    border-top: 1px solid #ddd;
                    font-size: 12px;
                    color: #777;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>🔔 New Contact Form Submission</h2>
                </div>
                <div class="content">
                    <div class="field">
                        <div class="field-label">Submission ID:</div>
                        <div class="field-value">#{submission_id}</div>
                    </div>

                    <div class="field">
                        <div class="field-label">From:</div>
                        <div class="field-value">{submission.name}</div>
                    </div>

                    <div class="field">
                        <div class="field-label">Email:</div>
                        <div class="field-value"><a href="mailto:{submission.email}">{submission.email}</a></div>
                    </div>

                    <div class="field">
                        <div class="field-label">Category:</div>
                        <div class="field-value">{submission.category}</div>
                    </div>

                    <div class="field">
                        <div class="field-label">Subject:</div>
                        <div class="field-value">{submission.subject}</div>
                    </div>

                    <div class="field">
                        <div class="field-label">Message:</div>
                        <div class="message-box">
                            {submission.message.replace(chr(10), '<br>')}
                        </div>
                    </div>

                    <div class="footer">
                        <p>This is an automated notification from PodcastGuestLaunch contact form.</p>
                        <p>To respond, reply directly to {submission.email}</p>
                    </div>
                </div>
            </div>
        </body>
        </html>
        """

        # Create plain text email body (fallback)
        text_body = f"""
New Contact Form Submission
============================

Submission ID: #{submission_id}

From: {submission.name}
Email: {submission.email}
Category: {submission.category}
Subject: {submission.subject}

Message:
--------
{submission.message}

========================
This is an automated notification from PodcastGuestLaunch contact form.
To respond, reply directly to {submission.email}
        """

        # Send email using existing EmailService
        result = await email_service._send_email(
            to_email=support_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body
        )

        if result:
            logger.info(f"Support notification email sent for submission {submission_id} to {support_email}")
        else:
            logger.warning(f"Failed to send support notification email for submission {submission_id}")

        return result

    except Exception as e:
        logger.exception(f"Error in send_support_notification: {e}")
        return False
