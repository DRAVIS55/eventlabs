from django.shortcuts import render
from django.http import JsonResponse, HttpResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
import json
import logging
from datetime import timedelta
import qrcode
from io import BytesIO
import base64
import random

from .models import (
    Event, Ticket, TicketTransfer, Squad, 
    SquadMembership, BotDetection, UserSession,
    TicketSession, QRVerification
)

logger = logging.getLogger(__name__)


def index(request):
    """Main page with all events"""
    events = Event.objects.all()
    return render(request, 'index.html', {'events': events})


def create_user_session(request, user):
    """Create a new user session"""
    # Create new session
    session = UserSession.objects.create(
        user=user,
        session_key=request.session.session_key,
        ip_address=request.META.get('REMOTE_ADDR', ''),
        user_agent=request.META.get('HTTP_USER_AGENT', '')
    )
    return session


def get_current_session(request):
    """Get current user session"""
    if not request.user.is_authenticated:
        return None
    
    session_key = request.session.session_key
    if not session_key:
        request.session.create()
        session_key = request.session.session_key
    
    try:
        session = UserSession.objects.get(
            user=request.user,
            session_key=session_key,
            is_active=True
        )
        # Update last activity
        session.save()
        return session
    except UserSession.DoesNotExist:
        # Create new session
        return create_user_session(request, request.user)


def end_user_session(request):
    """End current user session"""
    if request.user.is_authenticated:
        session_key = request.session.session_key
        if session_key:
            UserSession.objects.filter(
                user=request.user,
                session_key=session_key
            ).update(is_active=False)


@csrf_exempt
@require_http_methods(["POST"])
def user_login(request):
    """Handle user login"""
    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')
        force = data.get('force', False)
        
        if not username or not password:
            return JsonResponse({
                'success': False,
                'error': 'Username and password required'
            }, status=400)
        
        user = authenticate(request, username=username, password=password)
        if user is not None:
            # Check for existing active sessions
            active_sessions = UserSession.objects.filter(user=user, is_active=True)
            
            if active_sessions.exists() and not force:
                return JsonResponse({
                    'success': False,
                    'error': 'User already has an active session. Please logout from other devices first.'
                }, status=400)
            
            # End existing sessions if force login
            if force:
                active_sessions.update(is_active=False)
            
            login(request, user)
            
            # Create user session
            session = create_user_session(request, user)
            
            return JsonResponse({
                'success': True,
                'username': user.username,
                'session_id': session.id,
                'message': 'Login successful!'
            })
        else:
            return JsonResponse({
                'success': False,
                'error': 'Invalid username or password'
            }, status=400)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Login error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def user_logout(request):
    """Handle user logout"""
    try:
        # End user session
        end_user_session(request)
        
        # Logout from Django
        logout(request)
        
        return JsonResponse({'success': True, 'message': 'Logged out successfully'})
    except Exception as e:
        logger.error(f"Logout error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def user_register(request):
    """Handle user registration"""
    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')
        email = data.get('email', '')
        
        if not username or not password:
            return JsonResponse({
                'success': False,
                'error': 'Username and password required'
            }, status=400)
        
        if User.objects.filter(username=username).exists():
            return JsonResponse({
                'success': False,
                'error': 'Username already exists'
            }, status=400)
        
        user = User.objects.create_user(username=username, password=password, email=email)
        login(request, user)
        
        # Create user session
        session = create_user_session(request, user)
        
        return JsonResponse({
            'success': True,
            'username': user.username,
            'session_id': session.id,
            'message': 'Registration successful!'
        })
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Registration error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


def get_current_user(request):
    """Get current logged in user info"""
    try:
        if request.user.is_authenticated:
            session = get_current_session(request)
            return JsonResponse({
                'is_authenticated': True,
                'username': request.user.username,
                'user_id': request.user.id,
                'session_id': session.id if session else None
            })
        return JsonResponse({
            'is_authenticated': False
        })
    except Exception as e:
        logger.error(f"Get current user error: {str(e)}")
        return JsonResponse({'is_authenticated': False})


def get_events(request):
    """AJAX endpoint to get all events"""
    try:
        events = Event.objects.all().order_by('date')
        events_data = []
        for event in events:
            events_data.append({
                'id': event.id,
                'name': event.name,
                'description': event.description[:100] + '...' if event.description else '',
                'date': event.date.strftime('%Y-%m-%d %H:%M'),
                'venue': event.venue,
                'total_tickets': event.total_tickets,
                'available_tickets': event.available_tickets,
                'price': str(event.price),
            })
        return JsonResponse({'events': events_data})
    except Exception as e:
        logger.error(f"Get events error: {str(e)}")
        return JsonResponse({'error': 'Failed to load events'}, status=500)


@login_required
@csrf_exempt
@require_http_methods(["POST"])
def purchase_ticket(request):
    """AJAX endpoint to purchase a ticket"""
    try:
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'Please login to purchase tickets'}, status=401)
        
        data = json.loads(request.body)
        event_id = data.get('event_id')
        
        if not event_id:
            return JsonResponse({'error': 'Event ID required'}, status=400)
        
        # Bot detection
        ip = request.META.get('REMOTE_ADDR', '')
        user_agent = request.META.get('HTTP_USER_AGENT', '')
        
        bot_detection, created = BotDetection.objects.get_or_create(
            ip_address=ip,
            user_agent=user_agent
        )
        
        if bot_detection.is_blocked:
            return JsonResponse({'error': 'Access denied'}, status=403)
        
        # Check if this is likely a bot (too many requests)
        time_threshold = timezone.now() - timedelta(seconds=5)
        recent_requests = BotDetection.objects.filter(
            ip_address=ip,
            last_seen__gte=time_threshold
        ).count()
        
        if recent_requests > 5:
            bot_detection.is_blocked = True
            bot_detection.save()
            return JsonResponse({'error': 'Too many requests'}, status=429)
        
        bot_detection.request_count += 1
        bot_detection.save()
        
        with transaction.atomic():
            try:
                event = Event.objects.select_for_update().get(id=event_id)
                
                # Check if tickets are available
                if event.available_tickets <= 0:
                    return JsonResponse({'error': 'No tickets available'}, status=400)
                
                # Get current user session
                user_session = get_current_session(request)
                if not user_session:
                    return JsonResponse({'error': 'No active session'}, status=400)
                
                # Create ticket
                ticket = Ticket.objects.create(
                    event=event,
                    owner=request.user,
                    status='sold',
                    price_paid=event.price
                )
                
                # Create session QR for ticket
                ticket_session = ticket.create_session_qr(user_session)
                
                return JsonResponse({
                    'success': True,
                    'ticket_id': ticket.id,
                    'qr_code': ticket_session.qr_code,
                    'session_id': user_session.id,
                    'expires_at': ticket_session.expires_at.isoformat(),
                    'message': 'Ticket purchased successfully! QR code valid for 5 minutes.'
                })
                
            except Event.DoesNotExist:
                return JsonResponse({'error': 'Event not found'}, status=404)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Purchase ticket error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
def get_my_tickets(request):
    """AJAX endpoint to get user's tickets"""
    try:
        user_session = get_current_session(request)
        if not user_session:
            return JsonResponse({'error': 'No active session'}, status=400)
        
        tickets = Ticket.objects.filter(
            owner=request.user
        ).select_related('event').order_by('-created_at')
        
        tickets_data = []
        for ticket in tickets:
            try:
                # Get active QR for this session
                active_qr = ticket.get_active_qr(user_session)
                
                tickets_data.append({
                    'id': ticket.id,
                    'event_name': ticket.event.name,
                    'event_date': ticket.event.date.strftime('%Y-%m-%d %H:%M'),
                    'qr_code': active_qr.qr_code if active_qr else None,
                    'qr_expires_at': active_qr.expires_at.isoformat() if active_qr else None,
                    'qr_valid': active_qr.is_valid() if active_qr else False,
                    'has_active_qr': active_qr is not None,
                    'status': ticket.get_status_display(),
                    'price_paid': str(ticket.price_paid) if ticket.price_paid else '0.00',
                })
            except Exception as e:
                logger.error(f"Error processing ticket {ticket.id}: {str(e)}")
                continue
        
        return JsonResponse({'tickets': tickets_data})
    except Exception as e:
        logger.error(f"Get my tickets error: {str(e)}")
        return JsonResponse({'error': 'Failed to load tickets'}, status=500)


@login_required
@csrf_exempt
@require_http_methods(["POST"])
def generate_ticket_qr(request):
    """Generate a new QR code for a ticket in current session"""
    try:
        data = json.loads(request.body)
        ticket_id = data.get('ticket_id')
        
        if not ticket_id:
            return JsonResponse({'error': 'Ticket ID required'}, status=400)
        
        user_session = get_current_session(request)
        if not user_session:
            return JsonResponse({'error': 'No active session'}, status=400)
        
        try:
            ticket = Ticket.objects.get(id=ticket_id, owner=request.user)
            
            # Check if ticket can generate QR
            if ticket.status not in ['sold', 'transferred']:
                return JsonResponse({'error': 'Ticket cannot generate QR code'}, status=400)
            
            # Create new session QR
            ticket_session = ticket.create_session_qr(user_session)
            
            return JsonResponse({
                'success': True,
                'qr_code': ticket_session.qr_code,
                'expires_at': ticket_session.expires_at.isoformat(),
                'sequence': ticket_session.sequence,
                'message': 'QR code generated! Valid for 5 minutes.'
            })
            
        except Ticket.DoesNotExist:
            return JsonResponse({'error': 'Ticket not found'}, status=404)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Generate QR error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
def generate_qr_image(request, ticket_id):
    """Generate QR code image for ticket verification"""
    if not request.user.is_authenticated:
        return HttpResponse("Please login to view QR code", status=401)
    
    try:
        ticket = Ticket.objects.get(id=ticket_id, owner=request.user)
        user_session = get_current_session(request)
        
        if not user_session:
            return HttpResponse("No active session", status=400)
        
        # Get or create active ticket session
        ticket_session = ticket.get_active_qr(user_session)
        if not ticket_session:
            ticket_session = ticket.create_session_qr(user_session)
        
        # Create verification URL
        verification_url = request.build_absolute_uri(
            reverse('verify_ticket', args=[ticket_session.qr_code])
        )
        
        # Generate QR code image
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(verification_url)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        
        # Convert to response
        buffer = BytesIO()
        img.save(buffer, format='PNG')
        buffer.seek(0)
        
        return HttpResponse(buffer, content_type='image/png')
        
    except Ticket.DoesNotExist:
        return HttpResponse("Ticket not found", status=404)


@login_required
@require_http_methods(["GET"])
def get_qr_code_url(request, ticket_id):
    """Get QR code image URL for a ticket"""
    try:
        ticket = Ticket.objects.get(id=ticket_id, owner=request.user)
        user_session = get_current_session(request)
        
        if not user_session:
            return JsonResponse({'error': 'No active session'}, status=400)
        
        # Get or create active ticket session
        ticket_session = ticket.get_active_qr(user_session)
        if not ticket_session:
            ticket_session = ticket.create_session_qr(user_session)
        
        qr_url = request.build_absolute_uri(
            reverse('qr_image', args=[ticket.id])
        )
        
        verification_url = request.build_absolute_uri(
            reverse('verify_ticket', args=[ticket_session.qr_code])
        )
        
        return JsonResponse({
            'success': True,
            'qr_image_url': qr_url,
            'verification_url': verification_url,
            'expires_at': ticket_session.expires_at.isoformat(),
            'qr_code': ticket_session.qr_code
        })
        
    except Ticket.DoesNotExist:
        return JsonResponse({'error': 'Ticket not found'}, status=404)


def verify_ticket_page(request, qr_code):
    """Page for ticket verification with number challenge"""
    try:
        ticket_session = TicketSession.objects.select_related(
            'ticket', 'ticket__event', 'user_session', 'user_session__user'
        ).get(
            qr_code=qr_code,
            is_active=True
        )
        
        # Check if session is valid
        if not ticket_session.is_valid():
            ticket_session.expire()
            return render(request, 'verification_page.html', {
                'error': 'This QR code has expired. Please generate a new one.',
                'user': request.user,
                'qr_code': qr_code
            })
        
        # Check if user is authenticated
        if not request.user.is_authenticated:
            return render(request, 'verification_page.html', {
                'error': 'Please login to verify tickets',
                'user': request.user,
                'qr_code': qr_code
            })
        
        # Check if user is staff or superuser
        if not request.user.is_staff and not request.user.is_superuser:
            return render(request, 'verification_page.html', {
                'error': 'You do not have permission to verify tickets. Only staff members can verify tickets.',
                'user': request.user,
                'qr_code': qr_code
            })
        
        # Create or get existing verification challenge
        verification = QRVerification.objects.filter(
            ticket_session=ticket_session,
            is_verified=False
        ).first()
        
        if not verification or not verification.is_valid():
            # Create new challenge
            verification = QRVerification.objects.create(
                ticket_session=ticket_session
            )
        
        context = {
            'user': request.user,
            'ticket': ticket_session.ticket,
            'session': ticket_session.user_session,
            'verification': verification,
            'challenge_numbers': verification.challenge_numbers.split(','),
            'expires_at': verification.expires_at,
            'qr_code': qr_code,
            'error': None
        }
        
        return render(request, 'verification_page.html', context)
        
    except TicketSession.DoesNotExist:
        return render(request, 'verification_page.html', {
            'error': 'Invalid QR code',
            'user': request.user,
            'qr_code': qr_code
        })


@csrf_exempt
@require_http_methods(["POST"])
def submit_verification(request, qr_code):
    """Submit number verification for ticket"""
    try:
        data = json.loads(request.body)
        selected_number = data.get('number')
        
        if selected_number is None:
            return JsonResponse({'success': False, 'error': 'Number required'})
        
        ticket_session = TicketSession.objects.get(
            qr_code=qr_code,
            is_active=True
        )
        
        # Get active verification
        verification = QRVerification.objects.filter(
            ticket_session=ticket_session,
            is_verified=False
        ).first()
        
        if not verification:
            return JsonResponse({
                'success': False, 
                'error': 'No active verification challenge'
            })
        
        success, message = verification.verify(selected_number)
        
        if success:
            logger.info(f"Ticket {ticket_session.ticket.id} verified by {ticket_session.user_session.user.username}")
        
        return JsonResponse({
            'success': success,
            'message': message,
            'ticket_id': ticket_session.ticket.id,
            'event_name': ticket_session.ticket.event.name
        })
        
    except TicketSession.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Invalid QR code'})
    except Exception as e:
        logger.error(f"Verification error: {str(e)}")
        return JsonResponse({'success': False, 'error': 'Server error'})


@csrf_exempt
@require_http_methods(["POST"])
def scan_ticket_qr(request):
    """Endpoint to scan/validate a ticket QR code"""
    try:
        data = json.loads(request.body)
        qr_code = data.get('qr_code')
        
        if not qr_code:
            return JsonResponse({'error': 'QR code required'}, status=400)
        
        try:
            # Find the ticket session
            ticket_session = TicketSession.objects.select_related(
                'ticket', 'ticket__event', 'user_session', 'user_session__user'
            ).get(
                qr_code=qr_code,
                is_active=True
            )
            
            # Validate the session
            if not ticket_session.is_valid():
                ticket_session.expire()
                return JsonResponse({
                    'valid': False,
                    'error': 'QR code has expired'
                }, status=400)
            
            # Get ticket details
            ticket = ticket_session.ticket
            
            # Return validation result
            return JsonResponse({
                'valid': True,
                'ticket_id': ticket.id,
                'event_name': ticket.event.name,
                'event_date': ticket.event.date.isoformat(),
                'owner': ticket.owner.username if ticket.owner else 'Unknown',
                'session_user': ticket_session.user_session.user.username,
                'session_created': ticket_session.created_at.isoformat(),
                'expires_at': ticket_session.expires_at.isoformat(),
                'sequence': ticket_session.sequence,
                'qr_code': qr_code,
                'message': 'Valid ticket QR code'
            })
            
        except TicketSession.DoesNotExist:
            return JsonResponse({
                'valid': False,
                'error': 'Invalid QR code'
            }, status=400)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Scan QR error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
@csrf_exempt
@require_http_methods(["POST"])
def transfer_ticket(request):
    """AJAX endpoint to transfer ticket"""
    try:
        data = json.loads(request.body)
        ticket_id = data.get('ticket_id')
        to_username = data.get('to_username')
        
        if not ticket_id or not to_username:
            return JsonResponse({'error': 'Ticket ID and username required'}, status=400)
        
        with transaction.atomic():
            try:
                ticket = Ticket.objects.select_for_update().get(
                    id=ticket_id, 
                    owner=request.user
                )
                
                # Check if ticket can be transferred
                if ticket.status not in ['sold', 'transferred']:
                    return JsonResponse({'error': 'Ticket cannot be transferred'}, status=400)
                
                # Get recipient user
                try:
                    to_user = User.objects.get(username=to_username)
                except User.DoesNotExist:
                    return JsonResponse({'error': 'User not found'}, status=404)
                
                # Calculate transfer fee (5% of original price)
                transfer_fee = float(ticket.price_paid or 0) * 0.05
                
                # Create transfer request
                transfer = TicketTransfer.objects.create(
                    ticket=ticket,
                    from_user=request.user,
                    to_user=to_user,
                    transfer_fee=transfer_fee
                )
                
                return JsonResponse({
                    'success': True,
                    'transfer_id': transfer.id,
                    'fee': str(transfer_fee),
                    'message': f'Transfer request sent to {to_username}'
                })
                
            except Ticket.DoesNotExist:
                return JsonResponse({'error': 'Ticket not found'}, status=404)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Transfer ticket error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
@csrf_exempt
@require_http_methods(["POST"])
def accept_transfer(request):
    """AJAX endpoint to accept ticket transfer"""
    try:
        data = json.loads(request.body)
        transfer_id = data.get('transfer_id')
        
        if not transfer_id:
            return JsonResponse({'error': 'Transfer ID required'}, status=400)
        
        with transaction.atomic():
            try:
                transfer = TicketTransfer.objects.select_for_update().get(
                    id=transfer_id,
                    to_user=request.user,
                    status='pending'
                )
                
                # Check if transfer expired
                if timezone.now() > transfer.expires_at:
                    transfer.status = 'expired'
                    transfer.save()
                    return JsonResponse({'error': 'Transfer expired'}, status=400)
                
                # Complete transfer
                transfer.status = 'accepted'
                transfer.save()
                
                # Update ticket owner
                ticket = transfer.ticket
                ticket.owner = request.user
                ticket.status = 'transferred'
                ticket.save()
                
                # End all active sessions for this ticket
                TicketSession.objects.filter(
                    ticket=ticket,
                    is_active=True
                ).update(is_active=False)
                
                return JsonResponse({
                    'success': True,
                    'message': 'Ticket transferred successfully!'
                })
                
            except TicketTransfer.DoesNotExist:
                return JsonResponse({'error': 'Transfer not found'}, status=404)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Accept transfer error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
def get_pending_transfers(request):
    """Get pending transfers for the user"""
    try:
        pending_received = TicketTransfer.objects.filter(
            to_user=request.user,
            status='pending'
        ).select_related('ticket', 'ticket__event', 'from_user').order_by('-created_at')
        
        transfers_data = []
        for transfer in pending_received:
            try:
                transfers_data.append({
                    'id': transfer.id,
                    'ticket_id': transfer.ticket.id,
                    'event_name': transfer.ticket.event.name,
                    'from_user': transfer.from_user.username,
                    'transfer_fee': str(transfer.transfer_fee),
                    'expires_at': transfer.expires_at.strftime('%Y-%m-%d %H:%M')
                })
            except Exception as e:
                logger.error(f"Error processing transfer {transfer.id}: {str(e)}")
                continue
        
        return JsonResponse({'transfers': transfers_data})
    except Exception as e:
        logger.error(f"Get pending transfers error: {str(e)}")
        return JsonResponse({'error': 'Failed to load transfers'}, status=500)


@login_required
@csrf_exempt
@require_http_methods(["POST"])
def create_squad(request):
    """AJAX endpoint to create a squad"""
    try:
        data = json.loads(request.body)
        squad_name = data.get('squad_name')
        event_id = data.get('event_id')
        member_usernames = data.get('members', [])
        
        if not squad_name or not event_id:
            return JsonResponse({'error': 'Squad name and event ID required'}, status=400)
        
        with transaction.atomic():
            try:
                event = Event.objects.get(id=event_id)
                
                # Create squad
                squad = Squad.objects.create(
                    name=squad_name,
                    event=event
                )
                
                # Add creator as member
                SquadMembership.objects.create(
                    squad=squad,
                    user=request.user
                )
                
                # Add other members
                for username in member_usernames:
                    try:
                        user = User.objects.get(username=username.strip())
                        SquadMembership.objects.create(
                            squad=squad,
                            user=user
                        )
                    except User.DoesNotExist:
                        pass  # Skip invalid usernames
                
                return JsonResponse({
                    'success': True,
                    'squad_id': squad.id,
                    'message': f'Squad "{squad_name}" created successfully!'
                })
                
            except Event.DoesNotExist:
                return JsonResponse({'error': 'Event not found'}, status=404)
            
    except json.JSONDecodeError:
        return JsonResponse({'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Create squad error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
def get_user_squads(request):
    """Get all squads user is part of"""
    try:
        memberships = SquadMembership.objects.filter(
            user=request.user
        ).select_related('squad', 'squad__event').order_by('-joined_at')
        
        squads_data = []
        
        for membership in memberships:
            try:
                squad = membership.squad
                member_count = squad.members.count()
                
                squads_data.append({
                    'id': squad.id,
                    'name': squad.name,
                    'event_name': squad.event.name,
                    'event_date': squad.event.date.strftime('%Y-%m-%d %H:%M'),
                    'member_count': member_count
                })
            except Exception as e:
                logger.error(f"Error processing squad {membership.squad_id}: {str(e)}")
                continue
        
        return JsonResponse({'squads': squads_data})
    except Exception as e:
        logger.error(f"Get user squads error: {str(e)}")
        return JsonResponse({'error': 'Failed to load squads'}, status=500)


@login_required
def get_squad_tickets(request, squad_id):
    """AJAX endpoint to get all tickets in a squad"""
    try:
        squad = Squad.objects.get(id=squad_id)
        
        # Check if user is in squad
        if not squad.members.filter(id=request.user.id).exists():
            return JsonResponse({'error': 'Not a squad member'}, status=403)
        
        tickets_data = []
        for membership in squad.squadmembership_set.all():
            if membership.ticket:
                tickets_data.append({
                    'username': membership.user.username,
                    'ticket_id': membership.ticket.id,
                    'qr_code': membership.ticket.qr_code,
                    'status': membership.ticket.get_status_display(),
                })
        
        return JsonResponse({
            'squad_name': squad.name,
            'event': squad.event.name,
            'tickets': tickets_data
        })
        
    except Squad.DoesNotExist:
        return JsonResponse({'error': 'Squad not found'}, status=404)
    except Exception as e:
        logger.error(f"Get squad tickets error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)


@login_required
def get_active_sessions(request):
    """Get all active sessions for the current user"""
    try:
        sessions = UserSession.objects.filter(
            user=request.user,
            is_active=True
        ).order_by('-last_activity')
        
        sessions_data = []
        for session in sessions:
            sessions_data.append({
                'id': session.id,
                'ip_address': session.ip_address,
                'created_at': session.created_at.isoformat(),
                'last_activity': session.last_activity.isoformat(),
                'is_current': session.session_key == request.session.session_key
            })
        
        return JsonResponse({
            'sessions': sessions_data,
            'total_active': len(sessions_data)
        })
        
    except Exception as e:
        logger.error(f"Get active sessions error: {str(e)}")
        return JsonResponse({'error': 'Failed to load sessions'}, status=500)


@login_required
@csrf_exempt
@require_http_methods(["POST"])
def end_other_sessions(request):
    """End all other sessions for the current user"""
    try:
        current_session_key = request.session.session_key
        
        # End all other sessions
        UserSession.objects.filter(
            user=request.user,
            is_active=True
        ).exclude(
            session_key=current_session_key
        ).update(is_active=False)
        
        # Also end all ticket sessions for those ended user sessions
        TicketSession.objects.filter(
            user_session__user=request.user,
            user_session__is_active=False,
            is_active=True
        ).update(is_active=False)
        
        return JsonResponse({
            'success': True,
            'message': 'Other sessions ended successfully'
        })
        
    except Exception as e:
        logger.error(f"End other sessions error: {str(e)}")
        return JsonResponse({'error': 'Server error'}, status=500)