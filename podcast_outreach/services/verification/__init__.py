"""
Email Verification Services

This package contains services for verifying podcast contact emails
using the Kickbox API to minimize bounces and protect sender reputation.
"""

from .email_verifier import EmailVerificationService

__all__ = ['EmailVerificationService']
