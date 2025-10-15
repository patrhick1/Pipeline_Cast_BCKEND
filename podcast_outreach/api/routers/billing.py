"""
API endpoints for billing and subscription management.
"""

import json
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from typing import Dict, Optional, List, Any
import os
import logging
from datetime import datetime, timezone

from ..dependencies import get_current_user
from ...database.connection import get_db_pool
from ...database.queries.billing import BillingQueries
from ...config import FREE_PLAN_WEEKLY_DISCOVERY_LIMIT
from ...services.stripe_service import StripeService
from ...services.slack_notification_service import get_slack_service
from ...utils.pii_masking import mask_email, mask_user_id, safe_log_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])

# Request/Response Models
class PlanResponse(BaseModel):
    stripe_product_id: str
    stripe_price_id: str
    plan_type: str
    billing_period: str
    amount: int
    currency: str
    features: Dict[str, Any]

class CheckoutSessionRequest(BaseModel):
    plan_type: str = Field(..., description="Plan type: 'paid_basic', 'paid_premium', or a Stripe price ID (e.g., 'price_...')")
    billing_period: str = Field(..., description="Billing period: 'monthly' or 'yearly'")
    success_url: Optional[str] = Field(None, description="URL to redirect after successful payment")
    cancel_url: Optional[str] = Field(None, description="URL to redirect if customer cancels")

class CheckoutSessionResponse(BaseModel):
    checkout_url: str
    session_id: str

class SubscriptionResponse(BaseModel):
    subscription_id: Optional[str]
    plan_type: str
    status: str
    current_period_end: Optional[datetime]
    cancel_at_period_end: bool = False
    payment_method: Optional[Dict[str, Any]] = None


@router.get("/plans", response_model=List[PlanResponse])
async def get_available_plans():
    """Get all active subscription plans."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            plans = await BillingQueries.get_active_prices(conn)
            return [
                PlanResponse(
                    stripe_product_id=plan['stripe_product_id'],
                    stripe_price_id=plan['stripe_price_id'],
                    plan_type=plan['plan_type'],
                    billing_period=plan['billing_period'],
                    amount=plan['amount'],
                    currency=plan['currency'],
                    features=json.loads(plan['features']) if isinstance(plan['features'], str) else plan['features'] or {}
                )
                for plan in plans
            ]
        except Exception as e:
            logger.error(f"Failed to get available plans: {str(e)}")
            raise HTTPException(status_code=500, detail="Failed to retrieve subscription plans")

@router.post("/checkout-session", response_model=CheckoutSessionResponse)
async def create_checkout_session(
    request: CheckoutSessionRequest,
    current_user: dict = Depends(get_current_user)
):
    """Create a Stripe checkout session for subscription upgrade."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Get or create Stripe customer
            if not current_user.get('stripe_customer_id'):
                customer = await StripeService.create_customer(
                    email=current_user['username'],  # username is the email
                    name=current_user.get('full_name'),
                    metadata={'person_id': str(current_user['person_id'])}
                )
                await BillingQueries.update_customer_stripe_id(
                    conn, current_user['person_id'], customer.id
                )
                stripe_customer_id = customer.id
            else:
                stripe_customer_id = current_user['stripe_customer_id']
            
            # Check if plan_type is already a Stripe price ID
            if request.plan_type.startswith('price_'):
                # Direct price ID provided
                price_id = request.plan_type
            else:
                # Map plan type and billing period to Stripe price ID
                price_key = f"STRIPE_PRICE_{request.plan_type.upper()}_{request.billing_period.upper()}"
                price_id = os.getenv(price_key)
                
                if not price_id:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid plan type or billing period combination"
                    )
            
            # Create checkout session
            base_url = os.getenv('FRONTEND_ORIGIN', 'http://localhost:5173')
            success_url = request.success_url or f"{base_url}/billing/success?session_id={{CHECKOUT_SESSION_ID}}"
            cancel_url = request.cancel_url or f"{base_url}/billing"
            
            session = await StripeService.create_checkout_session(
                customer_id=stripe_customer_id,
                price_id=price_id,
                success_url=success_url,
                cancel_url=cancel_url,
                metadata={
                    'person_id': str(current_user['person_id']),
                    'plan_type': request.plan_type
                }
            )
            
            return CheckoutSessionResponse(
                checkout_url=session.url,
                session_id=session.id
            )
            
        except Exception as e:
            logger.error(f"Failed to create checkout session: {str(e)}")
            raise HTTPException(status_code=500, detail="Failed to create checkout session")

@router.get("/subscription", response_model=SubscriptionResponse)
async def get_subscription(current_user: dict = Depends(get_current_user)):
    """Get current subscription details."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Log current user data for debugging (with PII masking)
            logger.info(f"Getting subscription for user: {mask_email(current_user.get('username'))}, person_id: {mask_user_id(current_user.get('person_id'))}")
            logger.debug(f"Current user data: {safe_log_user(current_user)}")
            
            # Get client profile
            client_profile = await conn.fetchrow("""
                SELECT * FROM client_profiles WHERE person_id = $1
            """, current_user['person_id'])
            
            if not client_profile:
                logger.info(f"No client profile found for person_id: {mask_user_id(current_user['person_id'])}")
                return SubscriptionResponse(
                    subscription_id=None,
                    plan_type='free',
                    status='inactive',
                    current_period_end=None
                )
            
            logger.info(f"Client profile found: plan_type={client_profile['plan_type']}, subscription_provider_id={client_profile['subscription_provider_id']}")
            
            response = SubscriptionResponse(
                subscription_id=client_profile['subscription_provider_id'],
                plan_type=client_profile['plan_type'] or 'free',
                status=client_profile['subscription_status'] or 'inactive',
                current_period_end=client_profile['subscription_ends_at']
            )
            
            # If there's an active subscription, get details from Stripe
            if client_profile['subscription_provider_id']:
                try:
                    subscription = await StripeService.get_subscription(
                        client_profile['subscription_provider_id']
                    )
                    response.cancel_at_period_end = subscription.cancel_at_period_end
                    
                    # Get default payment method
                    if subscription.default_payment_method:
                        pm = subscription.default_payment_method
                        response.payment_method = {
                            'type': pm.type,
                            'last4': pm.card.last4 if hasattr(pm, 'card') else None,
                            'brand': pm.card.brand if hasattr(pm, 'card') else None
                        }
                except Exception as e:
                    logger.error(f"Failed to fetch Stripe subscription: {str(e)}")
                    # Continue without Stripe details - don't fail the entire request
            
            return response
            
        except Exception as e:
            logger.error(f"Failed to get subscription: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail="Failed to get subscription details")

@router.post("/cancel-subscription")
async def cancel_subscription(
    cancel_immediately: bool = False,
    current_user: dict = Depends(get_current_user)
):
    """Cancel subscription at end of billing period or immediately."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Get client profile
            client_profile = await conn.fetchrow("""
                SELECT * FROM client_profiles WHERE person_id = $1
            """, current_user['person_id'])
            
            if not client_profile or not client_profile['subscription_provider_id']:
                raise HTTPException(status_code=404, detail="No active subscription found")
            
            # Cancel in Stripe
            subscription = await StripeService.cancel_subscription(
                client_profile['subscription_provider_id'],
                cancel_at_period_end=not cancel_immediately
            )
            
            # Update database
            if cancel_immediately:
                await BillingQueries.update_client_subscription(
                    conn,
                    client_profile['client_profile_id'],
                    subscription.id,
                    'canceled',
                    None,
                    'free',
                    FREE_PLAN_WEEKLY_DISCOVERY_LIMIT
                )
            else:
                # Just update the subscription status
                await conn.execute("""
                    UPDATE client_profiles 
                    SET subscription_status = 'active_until_end'
                    WHERE client_profile_id = $1
                """, client_profile['client_profile_id'])
            
            return {"message": "Subscription cancelled successfully"}
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to cancel subscription: {str(e)}")
            raise HTTPException(status_code=500, detail="Failed to cancel subscription")

@router.get("/portal-session")
async def create_portal_session(
    return_url: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    """Create a Stripe billing portal session for customer self-service."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            stripe_customer_id = current_user.get('stripe_customer_id')
            
            # If not in session, fetch from database
            if not stripe_customer_id:
                person = await conn.fetchrow("""
                    SELECT stripe_customer_id FROM people WHERE person_id = $1
                """, current_user['person_id'])
                
                if person:
                    stripe_customer_id = person['stripe_customer_id']
            
            if not stripe_customer_id:
                raise HTTPException(status_code=404, detail="No billing account found")
            
            base_url = os.getenv('FRONTEND_ORIGIN', 'http://localhost:5173')
            return_url = return_url or f"{base_url}/billing"
            
            session = await StripeService.create_billing_portal_session(
                stripe_customer_id,
                return_url
            )
            
            # Return redirect response
            return RedirectResponse(url=session.url, status_code=303)
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to create portal session: {str(e)}")
            raise HTTPException(status_code=500, detail="Failed to create billing portal session")

@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(None, alias="Stripe-Signature")
):
    """Handle Stripe webhook events."""
    webhook_secret = os.getenv('STRIPE_WEBHOOK_SECRET')
    if not webhook_secret:
        logger.error("Stripe webhook secret not configured")
        raise HTTPException(status_code=500, detail="Webhook not configured")
    
    try:
        # Get raw body
        payload = await request.body()
        
        # Verify webhook signature
        event = await StripeService.verify_webhook_signature(
            payload, stripe_signature, webhook_secret
        )
        
        # Convert Stripe Event object to dictionary if needed
        if hasattr(event, 'to_dict_recursive'):
            event_dict = event.to_dict_recursive()
        elif hasattr(event, '__dict__'):
            event_dict = dict(event)
        else:
            event_dict = event
        
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Check if we've already processed this event
            is_new_event = await BillingQueries.record_webhook_event(
                conn, event_dict['id'], event_dict['type'], event_dict
            )
            
            if not is_new_event:
                logger.info(f"Webhook event {event_dict['id']} already processed")
                return {"received": True}
            
            try:
                # Handle different event types
                if event_dict['type'] == 'customer.subscription.created':
                    await handle_subscription_created(conn, event_dict['data']['object'])
                
                elif event_dict['type'] == 'customer.subscription.updated':
                    await handle_subscription_updated(conn, event_dict['data']['object'])
                
                elif event_dict['type'] == 'customer.subscription.deleted':
                    await handle_subscription_deleted(conn, event_dict['data']['object'])
                
                elif event_dict['type'] == 'invoice.paid':
                    await handle_invoice_paid(conn, event_dict['data']['object'])
                
                elif event_dict['type'] == 'invoice.payment_failed':
                    await handle_invoice_payment_failed(conn, event_dict['data']['object'])

                elif event_dict['type'] == 'charge.succeeded':
                    await handle_charge_succeeded(conn, event_dict['data']['object'])

                elif event_dict['type'] == 'payment_intent.succeeded':
                    await handle_payment_intent_succeeded(conn, event_dict['data']['object'])

                elif event_dict['type'] == 'checkout.session.completed':
                    await handle_checkout_session_completed(conn, event_dict['data']['object'])

                # Mark as processed
                await BillingQueries.mark_webhook_processed(conn, event_dict['id'])
                
            except Exception as e:
                logger.error(f"Error processing webhook event {event_dict['id']}: {str(e)}")
                await BillingQueries.mark_webhook_processed(
                    conn, event_dict['id'], error_message=str(e)
                )
                raise
        
        return {"received": True}
        
    except ValueError as e:
        logger.error(f"Invalid webhook signature: {str(e)}")
        raise HTTPException(status_code=400, detail="Invalid signature")
    except Exception as e:
        logger.error(f"Webhook processing error: {str(e)}")
        raise HTTPException(status_code=500, detail="Webhook processing failed")


# Webhook event handlers
async def handle_subscription_created(conn, subscription):
    """Handle new subscription creation."""
    customer_id = subscription['customer']
    
    # Get person by Stripe customer ID
    person = await BillingQueries.get_person_by_stripe_customer_id(conn, customer_id)
    if not person:
        logger.error(f"No person found for Stripe customer {customer_id}")
        return
    
    # Map plan type
    price_id = subscription['items']['data'][0]['price']['id']
    plan_type = StripeService.map_stripe_plan_to_internal(price_id)
    
    # Create subscription history
    await BillingQueries.create_subscription_history(
        conn,
        person['client_profile_id'],
        subscription['id'],
        price_id,
        subscription['items']['data'][0]['price'].get('product'),
        plan_type,
        subscription['status'],
        datetime.fromtimestamp(subscription['current_period_start'], tz=timezone.utc),
        datetime.fromtimestamp(subscription['current_period_end'], tz=timezone.utc),
        cancel_at_period_end=subscription.get('cancel_at_period_end', False),
        trial_start=datetime.fromtimestamp(subscription['trial_start'], tz=timezone.utc) if subscription.get('trial_start') else None,
        trial_end=datetime.fromtimestamp(subscription['trial_end'], tz=timezone.utc) if subscription.get('trial_end') else None
    )
    
    # Determine weekly match allowance based on plan type
    weekly_match_allowance = {
        'free': 50,
        'paid_basic': 200,
        'paid_premium': 500
    }.get(plan_type, 50)  # Default to free tier if unknown
    
    # Update client profile
    await BillingQueries.update_client_subscription(
        conn,
        person['client_profile_id'],
        subscription['id'],
        subscription['status'],
        datetime.fromtimestamp(subscription['current_period_end'], tz=timezone.utc),
        plan_type,
        weekly_match_allowance
    )

    # Send Slack notification for new subscription
    try:
        slack_service = get_slack_service()
        await slack_service.send_subscription_created_notification(
            customer_email=person.get('username', 'Unknown'),
            customer_name=person.get('full_name'),
            plan_type=plan_type,
            subscription_id=subscription['id']
        )
    except Exception as e:
        logger.error(f"Failed to send Slack notification for subscription creation: {e}")

async def handle_subscription_updated(conn, subscription):
    """Handle subscription updates."""
    # Similar to created, but update existing records
    await handle_subscription_created(conn, subscription)
    
    # Update subscription history status
    await BillingQueries.update_subscription_status(
        conn,
        subscription['id'],
        subscription['status'],
        cancel_at_period_end=subscription.get('cancel_at_period_end', False),
        canceled_at=datetime.fromtimestamp(subscription['canceled_at'], tz=timezone.utc) if subscription.get('canceled_at') else None,
        current_period_start=datetime.fromtimestamp(subscription['current_period_start'], tz=timezone.utc),
        current_period_end=datetime.fromtimestamp(subscription['current_period_end'], tz=timezone.utc)
    )

async def handle_subscription_deleted(conn, subscription):
    """Handle subscription cancellation/deletion."""
    customer_id = subscription['customer']
    
    # Get person by Stripe customer ID
    person = await BillingQueries.get_person_by_stripe_customer_id(conn, customer_id)
    if not person:
        return
    
    # Update subscription history
    await BillingQueries.update_subscription_status(
        conn,
        subscription['id'],
        'canceled',
        ended_at=datetime.now(timezone.utc)
    )
    
    # Reset to free plan
    await BillingQueries.update_client_subscription(
        conn,
        person['client_profile_id'],
        None,  # Clear subscription ID
        'canceled',
        None,  # Clear end date
        'free',
        FREE_PLAN_WEEKLY_DISCOVERY_LIMIT
    )

    # Send Slack notification for subscription cancellation
    try:
        slack_service = get_slack_service()
        # Get plan type before it was cancelled
        plan_type = StripeService.map_stripe_plan_to_internal(
            subscription['items']['data'][0]['price']['id']
        ) if subscription.get('items') else None

        await slack_service.send_subscription_cancelled_notification(
            customer_email=person.get('username', 'Unknown'),
            customer_name=person.get('full_name'),
            plan_type=plan_type,
            subscription_id=subscription['id']
        )
    except Exception as e:
        logger.error(f"Failed to send Slack notification for subscription cancellation: {e}")

async def handle_invoice_paid(conn, invoice):
    """Handle successful invoice payment."""
    customer_id = invoice['customer']

    # Get person by Stripe customer ID
    person = await BillingQueries.get_person_by_stripe_customer_id(conn, customer_id)
    if not person:
        return

    # Invoice paid - no longer storing locally, Stripe handles this
    logger.info(f"Invoice paid for customer {customer_id}")

    # Send Slack notification
    try:
        slack_service = get_slack_service()

        # Get customer details
        customer_email = invoice.get('customer_email', 'Unknown')
        customer_name = invoice.get('customer_name')

        # Get subscription details if available
        subscription_id = invoice.get('subscription')
        plan_type = None

        if subscription_id:
            # Try to get plan type from subscription
            try:
                subscription = await StripeService.get_subscription(subscription_id)
                price_id = subscription['items']['data'][0]['price']['id']
                plan_type = StripeService.map_stripe_plan_to_internal(price_id)
            except Exception as e:
                logger.warning(f"Could not fetch subscription details: {e}")

        # Send notification
        await slack_service.send_payment_notification(
            amount=invoice.get('amount_paid', 0),
            currency=invoice.get('currency', 'usd'),
            customer_email=customer_email,
            customer_name=customer_name,
            plan_type=plan_type,
            subscription_id=subscription_id,
            invoice_id=invoice.get('id'),
            metadata=invoice.get('metadata')
        )
    except Exception as e:
        # Don't fail the webhook processing if Slack notification fails
        logger.error(f"Failed to send Slack notification for invoice payment: {e}")

async def handle_invoice_payment_failed(conn, invoice):
    """Handle failed invoice payment."""
    # Similar to paid, but with failed status
    customer_id = invoice['customer']
    
    person = await BillingQueries.get_person_by_stripe_customer_id(conn, customer_id)
    if not person:
        return
    
    # Invoice payment failed - no longer storing locally, Stripe handles this
    logger.warning(f"Invoice payment failed for customer {customer_id}")
    
    # Update subscription status if applicable
    if invoice.get('subscription') and person.get('client_profile_id'):
        await conn.execute("""
            UPDATE client_profiles
            SET subscription_status = 'past_due'
            WHERE client_profile_id = $1
        """, person['client_profile_id'])


async def handle_charge_succeeded(conn, charge):
    """
    Handle successful charge - captures ALL payment types including one-time payments.

    This handler is called for every successful charge, including:
    - Subscription invoice payments (will also trigger invoice.paid)
    - One-time payments via Payment Links
    - Checkout Session one-time payments
    - Direct card charges

    We deduplicate with invoice.paid to avoid double notifications for subscription charges.
    """
    customer_id = charge.get('customer')

    # Skip if no customer (shouldn't happen in practice)
    if not customer_id:
        logger.warning(f"Charge {charge.get('id')} has no customer - skipping Slack notification")
        return

    # DEDUPLICATION: Skip if this charge is associated with an invoice
    # Invoice charges will be handled by handle_invoice_paid to avoid duplicate notifications
    invoice_id = charge.get('invoice')
    if invoice_id:
        logger.debug(f"Charge {charge.get('id')} is for invoice {invoice_id} - will be handled by invoice.paid event")
        return

    # This is a one-time payment! Send Slack notification
    logger.info(f"One-time payment charge succeeded: {charge.get('id')} for customer {customer_id}")

    try:
        slack_service = get_slack_service()

        # Get customer details from charge
        billing_details = charge.get('billing_details', {})
        customer_email = billing_details.get('email', 'Unknown')
        customer_name = billing_details.get('name')

        # For one-time payments, try to get customer object for better details
        if customer_id and customer_email == 'Unknown':
            try:
                import stripe
                customer = stripe.Customer.retrieve(customer_id)
                customer_email = customer.get('email', customer_email)
                customer_name = customer_name or customer.get('name')
            except Exception as e:
                logger.debug(f"Could not retrieve customer details: {e}")

        # Get payment metadata
        metadata = charge.get('metadata', {})

        # Determine payment type from metadata or description
        payment_type = "One-Time Payment"
        description = charge.get('description', '')

        if 'plan_type' in metadata:
            payment_type = metadata.get('plan_type', payment_type)
        elif description:
            payment_type = description

        # Send Slack notification
        await slack_service.send_payment_notification(
            amount=charge.get('amount', 0),
            currency=charge.get('currency', 'usd'),
            customer_email=customer_email,
            customer_name=customer_name,
            plan_type=payment_type,
            subscription_id=None,  # No subscription for one-time payments
            invoice_id=None,
            metadata={
                **metadata,
                'charge_id': charge.get('id'),
                'payment_method': charge.get('payment_method_details', {}).get('type', 'card'),
                'description': description
            }
        )

        logger.info(f"Slack notification sent for one-time payment from {customer_email}")

    except Exception as e:
        # Don't fail the webhook processing if Slack notification fails
        logger.error(f"Failed to send Slack notification for charge: {e}")


async def handle_payment_intent_succeeded(conn, payment_intent):
    """
    Handle successful Payment Intent.

    Note: This may create duplicate notifications with charge.succeeded.
    We log it but don't send additional notifications to avoid spam.
    """
    logger.info(f"Payment Intent succeeded: {payment_intent.get('id')}")

    # Payment Intents automatically create charges, so charge.succeeded will handle the notification
    # We just log this for debugging purposes
    customer_id = payment_intent.get('customer')
    amount = payment_intent.get('amount', 0)
    logger.debug(f"Payment Intent: customer={customer_id}, amount={amount/100}, status={payment_intent.get('status')}")


async def handle_checkout_session_completed(conn, session):
    """
    Handle completed Checkout Session.

    Note: Checkout Sessions create either invoices or payment intents,
    which will trigger their respective events. We log this for tracking
    but don't send duplicate notifications.
    """
    logger.info(f"Checkout Session completed: {session.get('id')}")

    # Sessions trigger charge.succeeded or invoice.paid, so those will handle notifications
    # We just log this for debugging and analytics
    customer_id = session.get('customer')
    mode = session.get('mode')  # 'payment' or 'subscription'
    amount_total = session.get('amount_total', 0)

    logger.debug(f"Checkout Session: customer={customer_id}, mode={mode}, amount={amount_total/100}")

    # Optionally, you could track checkout session conversions here for analytics
