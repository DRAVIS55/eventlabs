from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required, user_passes_test
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.contrib.auth.models import User
from django.utils import timezone
from django.db.models import Count, Sum, Avg, Q
from django.core.paginator import Paginator
from .models import Event, Ticket, TicketTransfer, Squad, SquadMembership, BotDetection
import json
import logging
import csv
import io
import pandas as pd
from datetime import datetime, timedelta
from openpyxl import load_workbook

logger = logging.getLogger(__name__)

# Helper function to check if user is organizer
def is_organizer(user):
    return user.is_authenticated and (user.is_staff or user.groups.filter(name='Organizers').exists())

# Event Organizer Dashboard Main View
@login_required
@user_passes_test(is_organizer)
def organizer_dashboard(request):
    """Main organizer dashboard view"""
    return render(request, 'dashboard.html')

# ==================== EVENT MANAGEMENT VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def get_organizer_events(request):
    """Get all events for organizer view"""
    try:
        events = Event.objects.all().order_by('-date')
        events_data = []
        
        for event in events:
            sold_tickets = event.tickets.filter(status__in=['sold', 'transferred']).count()
            revenue = sum(t.price_paid or 0 for t in event.tickets.filter(status__in=['sold', 'transferred']))
            
            events_data.append({
                'id': event.id,
                'name': event.name,
                'description': event.description,
                'date': event.date.isoformat(),
                'venue': event.venue,
                'total_tickets': event.total_tickets,
                'available_tickets': event.available_tickets,
                'sold_tickets': sold_tickets,
                'price': str(event.price),
                'revenue': str(revenue),
                'created_at': event.created_at.isoformat(),
            })
        
        return JsonResponse({'success': True, 'events': events_data})
    except Exception as e:
        logger.error(f"Get organizer events error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def create_event(request):
    """Create a new event"""
    try:
        data = json.loads(request.body)
        
        # Validate required fields
        required_fields = ['name', 'description', 'date', 'venue', 'total_tickets', 'price']
        for field in required_fields:
            if field not in data:
                return JsonResponse({'success': False, 'error': f'{field} is required'}, status=400)
        
        # Parse date
        try:
            event_date = datetime.fromisoformat(data['date'].replace('Z', '+00:00'))
        except:
            return JsonResponse({'success': False, 'error': 'Invalid date format'}, status=400)
        
        # Create event
        event = Event.objects.create(
            name=data['name'],
            description=data['description'],
            date=event_date,
            venue=data['venue'],
            total_tickets=int(data['total_tickets']),
            price=float(data['price'])
        )
        
        # Create available tickets
        for i in range(event.total_tickets):
            Ticket.objects.create(
                event=event,
                status='available'
            )
        
        return JsonResponse({
            'success': True,
            'message': 'Event created successfully',
            'event_id': event.id
        })
        
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Create event error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["PUT", "POST"])
def update_event(request, event_id):
    """Update an existing event"""
    try:
        event = get_object_or_404(Event, id=event_id)
        data = json.loads(request.body)
        
        # Update fields
        if 'name' in data:
            event.name = data['name']
        if 'description' in data:
            event.description = data['description']
        if 'date' in data:
            try:
                event.date = datetime.fromisoformat(data['date'].replace('Z', '+00:00'))
            except:
                return JsonResponse({'success': False, 'error': 'Invalid date format'}, status=400)
        if 'venue' in data:
            event.venue = data['venue']
        if 'total_tickets' in data:
            new_total = int(data['total_tickets'])
            if new_total < event.tickets.count():
                return JsonResponse({
                    'success': False, 
                    'error': 'Cannot reduce total tickets below existing tickets count'
                }, status=400)
            
            # Add new available tickets if increasing total
            if new_total > event.total_tickets:
                for i in range(new_total - event.total_tickets):
                    Ticket.objects.create(event=event, status='available')
            
            event.total_tickets = new_total
        if 'price' in data:
            event.price = float(data['price'])
        
        event.save()
        
        return JsonResponse({
            'success': True,
            'message': 'Event updated successfully'
        })
        
    except Event.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Event not found'}, status=404)
    except Exception as e:
        logger.error(f"Update event error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def delete_event(request, event_id):
    """Delete an event"""
    try:
        event = get_object_or_404(Event, id=event_id)
        
        # Check if event has any sold tickets
        if event.tickets.filter(status='sold').exists():
            return JsonResponse({
                'success': False, 
                'error': 'Cannot delete event with sold tickets. Cancel it instead.'
            }, status=400)
        
        # Delete all related tickets first
        event.tickets.all().delete()
        # Delete the event
        event.delete()
        
        return JsonResponse({
            'success': True,
            'message': 'Event deleted successfully'
        })
        
    except Event.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Event not found'}, status=404)
    except Exception as e:
        logger.error(f"Delete event error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def cancel_event(request, event_id):
    """Cancel an event and refund/notify ticket holders"""
    try:
        event = get_object_or_404(Event, id=event_id)
        
        # Update all tickets to cancelled
        event.tickets.update(status='cancelled')
        
        # Here you would typically:
        # 1. Process refunds
        # 2. Send notifications to ticket holders
        # 3. Update any related records
        
        return JsonResponse({
            'success': True,
            'message': 'Event cancelled successfully',
            'tickets_affected': event.tickets.filter(status='cancelled').count()
        })
        
    except Event.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Event not found'}, status=404)
    except Exception as e:
        logger.error(f"Cancel event error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== TICKET VERIFICATION VIEWS ====================

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def verify_ticket(request):
    """Verify a ticket by QR code"""
    try:
        data = json.loads(request.body)
        qr_code = data.get('qr_code')
        
        if not qr_code:
            return JsonResponse({'success': False, 'error': 'QR code required'}, status=400)
        
        # Find ticket
        try:
            ticket = Ticket.objects.select_related('event', 'owner').get(qr_code=qr_code)
        except Ticket.DoesNotExist:
            return JsonResponse({'success': False, 'error': 'Invalid ticket'}, status=404)
        
        # Check if ticket is valid
        if ticket.status not in ['sold', 'transferred']:
            return JsonResponse({
                'success': False, 
                'error': f'Ticket is {ticket.get_status_display()}'
            })
        
        # Check QR code validity (anti-screenshot)
        if not ticket.is_qr_valid():
            return JsonResponse({
                'success': False,
                'error': 'QR code expired. Please refresh.'
            })
        
        # Check if already used
        if hasattr(ticket, 'used_at') and ticket.used_at:
            return JsonResponse({
                'success': False,
                'error': 'Ticket already used at ' + ticket.used_at.strftime('%Y-%m-%d %H:%M')
            })
        
        return JsonResponse({
            'success': True,
            'ticket': {
                'id': ticket.id,
                'event_name': ticket.event.name,
                'event_date': ticket.event.date.isoformat(),
                'owner': ticket.owner.username if ticket.owner else 'Unknown',
                'status': ticket.status,
                'qr_valid': ticket.is_qr_valid()
            }
        })
        
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        logger.error(f"Verify ticket error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def mark_ticket_used(request):
    """Mark a ticket as used at the venue"""
    try:
        data = json.loads(request.body)
        ticket_id = data.get('ticket_id')
        
        if not ticket_id:
            return JsonResponse({'success': False, 'error': 'Ticket ID required'}, status=400)
        
        ticket = get_object_or_404(Ticket, id=ticket_id)
        
        if ticket.status not in ['sold', 'transferred']:
            return JsonResponse({
                'success': False, 
                'error': f'Ticket is {ticket.get_status_display()} and cannot be used'
            })
        
        # Mark as used (you might want to add a used_at field to Ticket model)
        ticket.status = 'used'
        ticket.save()
        
        return JsonResponse({
            'success': True,
            'message': 'Ticket marked as used successfully'
        })
        
    except Ticket.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Ticket not found'}, status=404)
    except Exception as e:
        logger.error(f"Mark ticket used error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== BULK UPLOAD VIEWS ====================

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def bulk_upload_events(request):
    """Bulk upload events from CSV/Excel file"""
    try:
        if 'file' not in request.FILES:
            return JsonResponse({'success': False, 'error': 'No file uploaded'}, status=400)
        
        file = request.FILES['file']
        file_extension = file.name.split('.')[-1].lower()
        
        events_created = 0
        errors = []
        
        if file_extension == 'csv':
            # Process CSV file
            decoded_file = file.read().decode('utf-8')
            io_string = io.StringIO(decoded_file)
            reader = csv.DictReader(io_string)
            
            for row in reader:
                try:
                    # Validate required fields
                    required_fields = ['name', 'description', 'date', 'venue', 'total_tickets', 'price']
                    if not all(field in row for field in required_fields):
                        errors.append(f"Row {events_created + 1}: Missing required fields")
                        continue
                    
                    # Parse date
                    try:
                        event_date = datetime.strptime(row['date'], '%Y-%m-%d %H:%M')
                    except:
                        try:
                            event_date = datetime.fromisoformat(row['date'])
                        except:
                            errors.append(f"Row {events_created + 1}: Invalid date format")
                            continue
                    
                    # Create event
                    event = Event.objects.create(
                        name=row['name'],
                        description=row['description'],
                        date=event_date,
                        venue=row['venue'],
                        total_tickets=int(row['total_tickets']),
                        price=float(row['price'])
                    )
                    
                    # Create tickets
                    for i in range(event.total_tickets):
                        Ticket.objects.create(event=event, status='available')
                    
                    events_created += 1
                    
                except Exception as e:
                    errors.append(f"Row {events_created + 1}: {str(e)}")
                    
        elif file_extension in ['xlsx', 'xls']:
            # Process Excel file
            df = pd.read_excel(file)
            
            for index, row in df.iterrows():
                try:
                    # Parse date
                    if isinstance(row['date'], pd.Timestamp):
                        event_date = row['date'].to_pydatetime()
                    else:
                        try:
                            event_date = datetime.strptime(str(row['date']), '%Y-%m-%d %H:%M')
                        except:
                            event_date = datetime.fromisoformat(str(row['date']))
                    
                    # Create event
                    event = Event.objects.create(
                        name=row['name'],
                        description=row['description'],
                        date=event_date,
                        venue=row['venue'],
                        total_tickets=int(row['total_tickets']),
                        price=float(row['price'])
                    )
                    
                    # Create tickets
                    for i in range(event.total_tickets):
                        Ticket.objects.create(event=event, status='available')
                    
                    events_created += 1
                    
                except Exception as e:
                    errors.append(f"Row {index + 2}: {str(e)}")
        else:
            return JsonResponse({'success': False, 'error': 'Unsupported file format'}, status=400)
        
        return JsonResponse({
            'success': True,
            'message': f'Successfully created {events_created} events',
            'events_created': events_created,
            'errors': errors
        })
        
    except Exception as e:
        logger.error(f"Bulk upload error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== TRANSFER MANAGEMENT VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def get_all_transfers(request):
    """Get all ticket transfers (for organizer oversight)"""
    try:
        status = request.GET.get('status', 'pending')
        
        transfers = TicketTransfer.objects.select_related(
            'ticket', 'ticket__event', 'from_user', 'to_user'
        ).filter(status=status).order_by('-created_at')
        
        transfers_data = []
        for transfer in transfers:
            transfers_data.append({
                'id': transfer.id,
                'ticket_id': transfer.ticket.id,
                'event_name': transfer.ticket.event.name,
                'from_user': transfer.from_user.username,
                'to_user': transfer.to_user.username,
                'transfer_fee': str(transfer.transfer_fee),
                'status': transfer.status,
                'created_at': transfer.created_at.isoformat(),
                'expires_at': transfer.expires_at.isoformat()
            })
        
        return JsonResponse({'success': True, 'transfers': transfers_data})
        
    except Exception as e:
        logger.error(f"Get all transfers error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def approve_transfer(request, transfer_id):
    """Organizer approves a transfer"""
    try:
        transfer = get_object_or_404(TicketTransfer, id=transfer_id)
        
        if transfer.status != 'pending':
            return JsonResponse({
                'success': False, 
                'error': f'Transfer is already {transfer.status}'
            }, status=400)
        
        # Check if expired
        if timezone.now() > transfer.expires_at:
            transfer.status = 'expired'
            transfer.save()
            return JsonResponse({'success': False, 'error': 'Transfer has expired'}, status=400)
        
        # Approve transfer
        transfer.status = 'approved'
        transfer.save()
        
        # Transfer the ticket
        ticket = transfer.ticket
        ticket.owner = transfer.to_user
        ticket.status = 'transferred'
        ticket.generate_new_qr()
        ticket.save()
        
        return JsonResponse({
            'success': True,
            'message': 'Transfer approved successfully'
        })
        
    except TicketTransfer.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Transfer not found'}, status=404)
    except Exception as e:
        logger.error(f"Approve transfer error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def reject_transfer(request, transfer_id):
    """Organizer rejects a transfer"""
    try:
        transfer = get_object_or_404(TicketTransfer, id=transfer_id)
        
        if transfer.status != 'pending':
            return JsonResponse({
                'success': False, 
                'error': f'Transfer is already {transfer.status}'
            }, status=400)
        
        transfer.status = 'rejected'
        transfer.save()
        
        return JsonResponse({
            'success': True,
            'message': 'Transfer rejected'
        })
        
    except TicketTransfer.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Transfer not found'}, status=404)
    except Exception as e:
        logger.error(f"Reject transfer error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== SQUAD MANAGEMENT VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def get_all_squads(request):
    """Get all squads across events"""
    try:
        event_id = request.GET.get('event_id')
        
        squads = Squad.objects.all()
        if event_id:
            squads = squads.filter(event_id=event_id)
        
        squads = squads.select_related('event').prefetch_related('members').order_by('-created_at')
        
        squads_data = []
        for squad in squads:
            memberships = SquadMembership.objects.filter(squad=squad)
            tickets_assigned = memberships.filter(ticket__isnull=False).count()
            
            squads_data.append({
                'id': squad.id,
                'name': squad.name,
                'event_id': squad.event.id,
                'event_name': squad.event.name,
                'member_count': squad.members.count(),
                'tickets_assigned': tickets_assigned,
                'created_at': squad.created_at.isoformat()
            })
        
        return JsonResponse({'success': True, 'squads': squads_data})
        
    except Exception as e:
        logger.error(f"Get all squads error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
def get_squad_details(request, squad_id):
    """Get detailed squad information"""
    try:
        squad = get_object_or_404(Squad, id=squad_id)
        
        members_data = []
        for membership in SquadMembership.objects.filter(squad=squad).select_related('user', 'ticket'):
            members_data.append({
                'user_id': membership.user.id,
                'username': membership.user.username,
                'email': membership.user.email,
                'ticket_id': membership.ticket.id if membership.ticket else None,
                'ticket_status': membership.ticket.status if membership.ticket else None,
                'joined_at': membership.joined_at.isoformat()
            })
        
        return JsonResponse({
            'success': True,
            'squad': {
                'id': squad.id,
                'name': squad.name,
                'event_id': squad.event.id,
                'event_name': squad.event.name,
                'event_date': squad.event.date.isoformat(),
                'members': members_data,
                'created_at': squad.created_at.isoformat()
            }
        })
        
    except Squad.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Squad not found'}, status=404)
    except Exception as e:
        logger.error(f"Get squad details error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== REPORTING VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def get_reports(request):
    """Get comprehensive event reports"""
    try:
        # Time period filters
        period = request.GET.get('period', 'month')
        event_id = request.GET.get('event_id')
        
        # Base queryset
        events = Event.objects.all()
        if event_id:
            events = events.filter(id=event_id)
        
        # Date range based on period
        today = timezone.now()
        if period == 'week':
            start_date = today - timedelta(days=7)
        elif period == 'month':
            start_date = today - timedelta(days=30)
        elif period == 'year':
            start_date = today - timedelta(days=365)
        else:
            start_date = None
        
        if start_date:
            events = events.filter(date__gte=start_date)
        
        # Calculate metrics
        total_events = events.count()
        total_tickets_sold = Ticket.objects.filter(
            event__in=events,
            status__in=['sold', 'transferred']
        ).count()
        
        total_revenue = Ticket.objects.filter(
            event__in=events,
            status__in=['sold', 'transferred']
        ).aggregate(total=Sum('price_paid'))['total'] or 0
        
        avg_ticket_price = Ticket.objects.filter(
            event__in=events,
            status__in=['sold', 'transferred']
        ).aggregate(avg=Avg('price_paid'))['avg'] or 0
        
        # Event-specific data
        events_data = []
        for event in events:
            sold = event.tickets.filter(status__in=['sold', 'transferred']).count()
            revenue = sum(t.price_paid or 0 for t in event.tickets.filter(status__in=['sold', 'transferred']))
            
            events_data.append({
                'id': event.id,
                'name': event.name,
                'date': event.date.isoformat(),
                'sold_tickets': sold,
                'total_tickets': event.total_tickets,
                'revenue': float(revenue),
                'sell_through': round((sold / event.total_tickets * 100), 2) if event.total_tickets > 0 else 0
            })
        
        # Revenue over time for chart
        revenue_data = get_revenue_chart_data(period)
        
        return JsonResponse({
            'success': True,
            'summary': {
                'total_events': total_events,
                'total_tickets_sold': total_tickets_sold,
                'total_revenue': float(total_revenue),
                'avg_ticket_price': float(avg_ticket_price),
                'sell_through_rate': round((total_tickets_sold / sum(e.total_tickets for e in events) * 100), 2) if events else 0
            },
            'events': events_data,
            'revenue_chart': revenue_data
        })
        
    except Exception as e:
        logger.error(f"Get reports error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

def get_revenue_chart_data(period):
    """Helper function to generate revenue chart data"""
    today = timezone.now()
    
    if period == 'week':
        # Last 7 days
        labels = [(today - timedelta(days=i)).strftime('%a') for i in range(6, -1, -1)]
        data = []
        for i in range(7):
            day = today - timedelta(days=i)
            next_day = day + timedelta(days=1)
            revenue = Ticket.objects.filter(
                created_at__date=day.date(),
                status__in=['sold', 'transferred']
            ).aggregate(total=Sum('price_paid'))['total'] or 0
            data.insert(0, float(revenue))
            
    elif period == 'month':
        # Last 4 weeks
        labels = ['Week 1', 'Week 2', 'Week 3', 'Week 4']
        data = []
        for i in range(4):
            start = today - timedelta(weeks=i+1)
            end = today - timedelta(weeks=i)
            revenue = Ticket.objects.filter(
                created_at__range=[start, end],
                status__in=['sold', 'transferred']
            ).aggregate(total=Sum('price_paid'))['total'] or 0
            data.insert(0, float(revenue))
            
    else:
        # Last 12 months
        labels = [(today - timedelta(days=30*i)).strftime('%b') for i in range(11, -1, -1)]
        data = []
        for i in range(12):
            month = today - timedelta(days=30*i)
            revenue = Ticket.objects.filter(
                created_at__month=month.month,
                created_at__year=month.year,
                status__in=['sold', 'transferred']
            ).aggregate(total=Sum('price_paid'))['total'] or 0
            data.insert(0, float(revenue))
    
    return {
        'labels': labels,
        'data': data
    }

# ==================== DASHBOARD STATS VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def get_dashboard_stats(request):
    """Get dashboard statistics"""
    try:
        # Overall stats
        total_events = Event.objects.count()
        total_tickets_sold = Ticket.objects.filter(status__in=['sold', 'transferred']).count()
        total_revenue = Ticket.objects.filter(
            status__in=['sold', 'transferred']
        ).aggregate(total=Sum('price_paid'))['total'] or 0
        
        # Today's stats
        today = timezone.now().date()
        today_tickets_sold = Ticket.objects.filter(
            created_at__date=today,
            status__in=['sold', 'transferred']
        ).count()
        
        today_revenue = Ticket.objects.filter(
            created_at__date=today,
            status__in=['sold', 'transferred']
        ).aggregate(total=Sum('price_paid'))['total'] or 0
        
        # Upcoming events
        upcoming_events = Event.objects.filter(date__gte=timezone.now()).count()
        
        # Active customers (users with tickets)
        active_customers = User.objects.filter(
            tickets__status__in=['sold', 'transferred']
        ).distinct().count()
        
        return JsonResponse({
            'success': True,
            'stats': {
                'total_events': total_events,
                'total_tickets_sold': total_tickets_sold,
                'total_revenue': float(total_revenue),
                'today_tickets_sold': today_tickets_sold,
                'today_revenue': float(today_revenue),
                'upcoming_events': upcoming_events,
                'active_customers': active_customers
            }
        })
        
    except Exception as e:
        logger.error(f"Get dashboard stats error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== BOT DETECTION VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def get_bot_detections(request):
    """Get bot detection data for monitoring"""
    try:
        detections = BotDetection.objects.filter(
            last_seen__gte=timezone.now() - timedelta(days=7)
        ).order_by('-last_seen')[:100]
        
        detections_data = []
        for detection in detections:
            detections_data.append({
                'id': detection.id,
                'ip_address': detection.ip_address,
                'user_agent': detection.user_agent[:100],
                'request_count': detection.request_count,
                'first_seen': detection.first_seen.isoformat(),
                'last_seen': detection.last_seen.isoformat(),
                'is_blocked': detection.is_blocked
            })
        
        return JsonResponse({
            'success': True,
            'detections': detections_data,
            'total_blocked': detections.filter(is_blocked=True).count()
        })
        
    except Exception as e:
        logger.error(f"Get bot detections error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

@login_required
@user_passes_test(is_organizer)
@csrf_exempt
@require_http_methods(["POST"])
def block_bot(request, detection_id):
    """Manually block a bot IP"""
    try:
        detection = get_object_or_404(BotDetection, id=detection_id)
        detection.is_blocked = True
        detection.save()
        
        return JsonResponse({
            'success': True,
            'message': f'IP {detection.ip_address} blocked successfully'
        })
        
    except BotDetection.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Detection not found'}, status=404)
    except Exception as e:
        logger.error(f"Block bot error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

# ==================== EXPORT VIEWS ====================

@login_required
@user_passes_test(is_organizer)
def export_event_data(request, event_id):
    """Export event data (tickets, attendees) as CSV"""
    try:
        event = get_object_or_404(Event, id=event_id)
        
        # Create CSV response
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{event.name}_tickets.csv"'
        
        writer = csv.writer(response)
        writer.writerow(['Ticket ID', 'Owner', 'Email', 'Status', 'Price Paid', 'Purchase Date', 'QR Code'])
        
        tickets = Ticket.objects.filter(event=event).select_related('owner')
        for ticket in tickets:
            writer.writerow([
                ticket.id,
                ticket.owner.username if ticket.owner else 'N/A',
                ticket.owner.email if ticket.owner else 'N/A',
                ticket.get_status_display(),
                ticket.price_paid or 0,
                ticket.created_at.strftime('%Y-%m-%d %H:%M'),
                ticket.qr_code
            ])
        
        return response
        
    except Event.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Event not found'}, status=404)
    except Exception as e:
        logger.error(f"Export event data error: {str(e)}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)